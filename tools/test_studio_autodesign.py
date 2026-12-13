"""Autonomous draft integration with the original two-panel demo, real GPU and scripted model."""
import copy
import io
import json
import os
import tempfile
from pathlib import Path
from unittest.mock import patch

from PIL import Image

import engine_server
import project_v3
import studio_model
from projection import ROOT
from test_engine_server_e2e import _dispatch

PLAN = dict(summary="青绿底色与暖黄色识别带", template_id="racing_aerobatic", primary_color="#14353D",
            secondary_color="#69CEB6", accent_color="#FFAE42", material_mode="semi_gloss",
            title_text="TEST", number_text="07", mirror=False,
            motifs=[dict(view="右侧", shape="star", color="#EBEFF0", x=1160, y=340, width=84, height=84)])
APPROVE = dict(summary="保留当前构图", changes=[])


def check():
    folder = ROOT / "community/livery-studio/examples"
    vehicle = dict(name="Panels", model=str(folder / "two-panels.obj"), template=str(folder),
                   blk=str(folder / "two-panels.blk"))
    with patch.object(engine_server, "LiveEndpoint", side_effect=OSError):
        state = engine_server.EngineState(initial_vehicle=vehicle)
    handler = engine_server.make_handler(state, ROOT / "web/dist")
    route = "/api/agent/design"
    studio_model.save_settings(dict(protocol="chat_completions", base_url="http://127.0.0.1:1", model="demo"))
    aid = project_v3.register_asset_file(state.project, folder / "stripe.png")
    state.project["nodes"].append(project_v3.normalize_node(dict(kind="shape", name="Keep", locked=True)))
    state.project["groups"]["A"] = [state.model.blocks.at(0, "面板")]
    state.live_scope = "组合/A"
    state.project = project_v3.validate_v3(state.project)
    original = copy.deepcopy(state.project)

    def post(path, payload, status=200):
        code, _, raw = _dispatch(handler, "POST", path, payload)
        assert code == status, (code, raw.decode()[:500])
        return json.loads(raw)

    def send(**kwargs):
        return {"prompt": "制作试验涂装，编号 07", "expected_revision": state.revision(), **kwargs}

    for method in ("GET", "POST"):
        assert _dispatch(handler, method, route, {}, origin="https://untrusted.invalid")[0] == 403
    for payload in (send(asset_id="other"), send(vision="false"), send(expected_revision="stale")):
        post(route, payload, 400)

    def cancel(*args):
        job = json.loads(_dispatch(handler, "GET", route)[2])["job"]
        assert job["phase"] == "plan"
        post(route + "/cancel", dict(id="wrong"), 409)
        post(route, send(), 400)
        post(route + "/cancel", dict(id=job["id"]))
        return PLAN

    def stale(*args):
        post("/api/project/sync", {"selected_node": "changed"})
        return PLAN

    for effect in (cancel, stale, [dict(PLAN, asset_id="other")], [PLAN, dict(summary="bad", changes=[{"index": -1}])]):
        with patch.object(studio_model, "request_json", side_effect=effect):
            post(route, send(), 400)
        assert not state.model_request_in_flight and not state.design_job and not state.pending_proposal
        assert state.project == original and not state.design_proof

    with patch.object(studio_model, "request_json", side_effect=[PLAN, APPROVE]) as model:
        proposal = post(route, send(asset_id=aid, anchor=True))["proposal"]
        assert model.call_count == 2 and all(not call.args[-1] for call in model.call_args_list)
        assert str(folder) not in str(model.call_args_list)
        assert model.call_args_list[0].args[2]["geometry"]["selection"]["faces"] == 2
        assert state.project == original
        pid, draft = proposal["id"], proposal["preview_project"]
        assert draft["nodes"][:-1] == original["nodes"]
        layers = draft["nodes"][-1]["children"]
        assert layers[proposal["design"]["anchored"]]["scope"] == "组合/A"
        assert any(n.get("asset_id") == aid for n in layers)
        assert proposal["design"]["checks"] and proposal["design"]["reviews"][0]["applied"] == 0
        proof_path = route + "?proposal_id=" + pid
        code, headers, raw = _dispatch(handler, "GET", proof_path)
        assert code == 200 and headers["cache-control"] == "no-store"
        assert Image.open(io.BytesIO(raw)).size == (1120, 672)
        assert _dispatch(handler, "GET", proof_path, origin="https://untrusted.invalid")[0] == 403
        assert b"iVBOR" not in _dispatch(handler, "GET", "/api/live/poll")[2]
        post("/api/project/sync", {"view": "左侧", "camera": list(state.model.fitted("左侧"))})
        post("/api/live/respond", dict(proposal_id=pid, decision="reject"))
        assert state.project == original and _dispatch(handler, "GET", proof_path)[0] == 404

    adjust = dict(summary="提高底色亮度", changes=[dict(index=0, color="#235465")])
    with patch.object(studio_model, "request_json", side_effect=[PLAN, adjust, APPROVE]) as model:
        proposal = post(route, send(vision=True, asset_id=aid))["proposal"]
        assert model.call_count == 3
        # Copy the image list with each call in the implementation to preserve round-specific evidence.
        images = [call.args[-1] for call in model.call_args_list]
        assert all(len(row) == 2 and all(s.startswith("iVBOR") for s in row) for row in images)
        assert len({row[0] for row in images}) == 3
        assert proposal["design"]["reviews"][0]["applied"] == 1
        assert state.project == original
        post("/api/live/respond", dict(proposal_id=proposal["id"], decision="accept"))
        assert state.project["nodes"][:-1] == original["nodes"]
        assert state.project["nodes"][-1]["children"][0]["color_spec"]["target_color"] == "#235465"
        for row in proposal["design"]["checks"]:
            assert row["metrics"]["layer_overlap_ratio"] == 0.0, row
        assert not state.design_proof and not state.pending_proposal

    check_same_center_and_revision_guard()
    check_unavoidable_overlap_risk_report()
    print("PASS: scoped plan + real GPU proofs, 2/3 calls, local-only images, overlap avoidance, revision guard, cramped risk report, cancel, stale, reject, accept")


def _write_test_shell(folder: Path, *, half_w: float = 2.0, height: float = 1.05, roof: bool = True,
                      frame_span: bool = False) -> Path:
    body = ["mtllib test.mtl"]

    def quad(name, pts, u, v, w, h, paint=True):
        j = sum(ln.startswith("v ") for ln in body) + 1
        body.extend(["o " + name, "usemtl " + ("paint" if paint else "glass")])
        for (x, y, z), (s, t) in zip(pts, [(u, v), (u + w, v), (u + w, v + h), (u, v + h)]):
            body.extend([f"v {x} {y} {z}", f"vt {s} {t}"])
        body.extend([f"f {j}/{j} {j+1}/{j+1} {j+2}/{j+2}", f"f {j}/{j} {j+2}/{j+2} {j+3}/{j+3}"])

    for i, s in enumerate([1, -1]):
        quad(f"side{i}", [(-half_w * s, 0, s), (half_w * s, 0, s), (half_w * s, height, s), (-half_w * s, height, s)],
             0.01, 0.01 + i * 0.24, 0.98, 0.225)
        quad(f"end{i}", [(half_w * s, 0, s), (half_w * s, 0, -s), (half_w * s, height, -s), (half_w * s, height, s)],
             0.68, 0.51 + i * 0.24, 0.31, 0.225)
        quad(f"cabin{i}", [(-2.0 * s, height, s), (2.0 * s, height, s), (1.5 * s, 1.6, 0.85 * s), (-1.5 * s, 1.6, 0.85 * s)],
             0, 0, 1, 1, False)
    if frame_span:
        # Tiny paintable corner pins so fitted("右侧") frames the full 4.0x1.6 hull instead of zooming into the plaque
        quad("pin0", [(-2.0, 0.0, 1.0), (-1.98, 0.0, 1.0), (-1.98, 0.02, 1.0), (-2.0, 0.02, 1.0)], 0.96, 0.96, 0.02, 0.02)
        quad("pin1", [(1.98, 1.58, 1.0), (2.0, 1.58, 1.0), (2.0, 1.60, 1.0), (1.98, 1.60, 1.0)], 0.96, 0.92, 0.02, 0.02)
    if roof:
        quad("roof", [(-1.5, 1.6, 0.85), (1.5, 1.6, 0.85), (1.5, 1.6, -0.85), (-1.5, 1.6, -0.85)], 0.01, 0.51, 0.65, 0.47)
    (folder / "test.obj").write_text("\n".join(body) + "\n", encoding="utf-8")
    (folder / "test.mtl").write_text("newmtl paint\nmap_Kd paint.tga\nnewmtl glass\nKd 0.08 0.1 0.15\n", encoding="utf-8")
    (folder / "test.blk").write_text('replace_tex { from:t="paint*" to:t="paint.tga" }', encoding="utf-8")
    Image.new("RGBA", (1024, 1024), "#A4AEB4").save(folder / "paint.tga")
    cfg = folder / "shell.json"
    cfg.write_text(json.dumps(dict(name="Single body shell", model="test.obj", template=".", blk="test.blk")), encoding="utf-8")
    return cfg


def check_same_center_and_revision_guard():
    """Single-body shell puts hero art & title plate at the same center; verify auto-separation & round-2 guard."""
    with tempfile.TemporaryDirectory() as tmp:
        cfg = _write_test_shell(Path(tmp))
        with patch.object(engine_server, "LiveEndpoint", side_effect=OSError):
            state = engine_server.EngineState(initial_vehicle=str(cfg))
        handler = engine_server.make_handler(state, ROOT / "web/dist")
        aid = project_v3.register_asset_file(state.project, ROOT / "community/livery-studio/examples/stripe.png")
        state.project = project_v3.validate_v3(state.project)

        same_center_plan = dict(
            PLAN,
            summary="深青哑光搭配橙色条带，双侧编号 07。",
            template_id="racing_aerobatic",
            title_text="ARCADE",
            number_text="07",
            mirror=True,
            material_mode="matte",
            motifs=[dict(view="右侧", shape="star", color="#EBEFF0", x=799, y=584, width=96, height=96, angle=0)],
        )
        # Round 1 review changes base paint AND tries to drag the separated right nameplate back onto the hero decal!
        bad_reocclude = dict(
            summary="提亮底漆并尝试右移铭牌",
            changes=[dict(index=0, color="#215362"), dict(index=8, dx=180, dy=0)],
        )
        with patch.object(studio_model, "request_json", side_effect=[same_center_plan, bad_reocclude, APPROVE]):
            code, _, raw = _dispatch(handler, "POST", "/api/agent/design", {
                "prompt": "深青色哑光底漆，亮橙饰带，车身两侧加白色编号 07。",
                "expected_revision": state.revision(),
                "asset_id": aid,
                "vision": False,
                "anchor": False,
            })
            assert code == 200, raw.decode()[:500]
            proposal = json.loads(raw)["proposal"]

        layers = proposal["preview_project"]["nodes"][-1]["children"]
        design_rep = proposal["design"]
        assert design_rep["fitted"] >= 3
        # Color change on index 0 applied, re-occluding move on index 8 skipped!
        assert design_rep["reviews"][0]["applied"] == 1 and design_rep["reviews"][0]["skipped"] == 1
        assert layers[0]["color_spec"]["target_color"] == "#215362"

        hero_r, hero_l = layers[6], layers[7]
        plate_r, plate_l = layers[8], layers[9]
        num_r, num_l = layers[10], layers[11]
        motif = layers[12]

        assert abs(plate_r["x"] - hero_r["x"]) >= 180 or abs(plate_r["y"] - hero_r["y"]) >= 85
        assert abs(plate_l["x"] - hero_l["x"]) >= 180 or abs(plate_l["y"] - hero_l["y"]) >= 85
        # Bilateral mirror symmetry and positive left-to-right reading on both sides
        assert abs((plate_r["x"] + plate_l["x"]) - 1600.0) <= 6.0
        assert plate_r["angle"] == 0 and plate_l["angle"] == 0 and not plate_l["flip_x"]
        assert num_r["angle"] == 0 and num_l["angle"] == 0 and not num_l["flip_x"]
        assert abs(motif["x"] - hero_r["x"]) >= 90 or abs(motif["y"] - hero_r["y"]) >= 90
        for row in design_rep["checks"]:
            assert row["metrics"]["focus_visible_ratio"] >= 0.95, row
            assert row["metrics"]["layer_overlap_ratio"] == 0.0, row


def check_unavoidable_overlap_risk_report():
    """When paintable area is too tiny to separate all marks, surface visibility & layer overlap must be distinguished."""
    with tempfile.TemporaryDirectory() as tmp:
        # Only a ~92x76 px central plaque is paintable inside a full 4.0x1.6 camera frame, so 4 marks cannot all separate.
        cfg = _write_test_shell(Path(tmp), half_w=0.12, height=0.20, roof=False, frame_span=True)
        with patch.object(engine_server, "LiveEndpoint", side_effect=OSError):
            state = engine_server.EngineState(initial_vehicle=str(cfg))
        handler = engine_server.make_handler(state, ROOT / "web/dist")
        aid = project_v3.register_asset_file(state.project, ROOT / "community/livery-studio/examples/stripe.png")
        state.project = project_v3.validate_v3(state.project)

        cramped_plan = dict(
            PLAN,
            template_id="modern_tactical",
            title_text="ARCADE",
            number_text="07",
            mirror=False,
            motifs=[dict(view="右侧", shape="roundel", color="#EBEFF0", x=800, y=730, width=180, height=180, angle=0)],
        )
        with patch.object(studio_model, "request_json", side_effect=[cramped_plan, APPROVE]):
            code, _, raw = _dispatch(handler, "POST", "/api/agent/design", {
                "prompt": "紧凑铭牌与编号测试",
                "expected_revision": state.revision(),
                "asset_id": aid,
                "vision": False,
                "anchor": False,
            })
            assert code == 200, raw.decode()[:500]
            checks = json.loads(raw)["proposal"]["design"]["checks"]

        overlapped = [c for c in checks if c["metrics"]["layer_overlap_ratio"] > 0.01]
        assert overlapped, f"Expected unavoidable overlap on tiny plaque, got {checks}"
        for row in overlapped:
            assert row["overall_score"] < row["metrics"]["surface_score"], row
            assert row["overall_score"] < 95.0, row
            assert any("存在层间覆盖风险" in w for w in row["warnings"]), row


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {
            "WT_LIVERY_STUDIO_SETTINGS": str(Path(tmp) / "settings.json"),
            "LIVERY_STUDIO_SESSION_DIR": str(Path(tmp) / "sessions")}):
        check()
