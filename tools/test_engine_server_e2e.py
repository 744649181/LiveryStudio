"""End-to-end test for engine_server.py HTTP routes + Binary streams + GPU Bake + Web Dist + Live Agent batch proposals."""
from __future__ import annotations

import io
import json
import os
from pathlib import Path
import sys
import tempfile
from typing import Any
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))

import engine_server
from projection import ROOT


class _InMemorySocket:
    def __init__(self, raw_request: bytes) -> None:
        self._rfile = io.BytesIO(raw_request)
        self._wfile = io.BytesIO()

    def makefile(self, mode: str, *args: Any, **kwargs: Any) -> io.BytesIO:
        return self._rfile if "r" in mode else self._wfile

    def sendall(self, data: bytes) -> None:
        self._wfile.write(data)

    def settimeout(self, seconds: float) -> None:
        self.timeout = seconds

    def close(self) -> None:
        pass


def _dispatch(handler_cls: Any, method: str, path: str, payload: dict | None = None,
              *, origin: str | None = None) -> tuple[int, dict[str, str], bytes]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else b""
    req_lines = [
        f"{method} {path} HTTP/1.1\r\n",
        "Host: 127.0.0.1:8000\r\n",
    ]
    if origin:
        req_lines.append(f"Origin: {origin}\r\n")
    if payload is not None:
        req_lines.append("Content-Type: application/json\r\n")
        req_lines.append(f"Content-Length: {len(body)}\r\n")
    req_lines.append("\r\n")
    raw_req = "".join(req_lines).encode("utf-8") + body

    sock = _InMemorySocket(raw_req)
    dummy_server = type("DummyServer", (), {"server_name": "127.0.0.1", "server_port": 8000})()
    handler_cls(sock, ("127.0.0.1", 50000), dummy_server)
    raw_resp = sock._wfile.getvalue()
    head_bytes, resp_body = raw_resp.split(b"\r\n\r\n", 1)
    lines = head_bytes.decode("iso-8859-1").split("\r\n")
    status = int(lines[0].split(" ")[1])
    headers = {}
    for line in lines[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            headers[k.strip().lower()] = v.strip()
    return status, headers, resp_body


def run_e2e() -> None:
    web_dist = ROOT / "web/dist"
    assert (web_dist / "index.html").is_file(), "web/dist/index.html must be built first"

    with tempfile.TemporaryDirectory() as tmp_str:
        tmp = Path(tmp_str)
        os.environ["LIVERY_STUDIO_SESSION_DIR"] = str(tmp / "sessions")
        os.environ["WT_LIVERY_STUDIO_SETTINGS"] = str(tmp / "settings.json")

        state = engine_server.EngineState(initial_vehicle="plz05")
        handler_cls = engine_server.make_handler(state, web_dist)

        try:
            # 1. Static index.html serving
            closed = _InMemorySocket(b"GET / HTTP/1.0\r\n\r\n")
            with patch.object(closed, "sendall", side_effect=[None, ConnectionAbortedError()]) as sent:
                handler_cls(closed, ("127.0.0.1", 50000), None)
                assert sent.call_count == 2  # headers, then the cancelled body
            print("PASS: no second response after the window cancels a transfer")
            st, _, html_bytes = _dispatch(handler_cls, "GET", "/")
            assert st == 200 and '<div id="root">' in html_bytes.decode("utf-8") and b'type="module"' in html_bytes

            # 2. Bootstrap & binary geometry/blocks streams
            st, _, boot_bytes = _dispatch(handler_cls, "GET", "/api/bootstrap")
            boot = json.loads(boot_bytes.decode("utf-8"))
            assert st == 200 and boot["vehicle_meta"]["name"] == "PLZ-05"
            assert boot["version"] == json.loads(_dispatch(handler_cls, "GET", "/api/health")[2])["version"]
            before = state.revision()
            st, _, _ = _dispatch(handler_cls, "POST", "/api/project/sync",
                                  {"session_id": "previous-session", "selected_node": "stale"})
            assert st == 409 and state.revision() == before and state.live_selected_node is None
            print("PASS: stale window cannot sync to another engine session")
            camera = boot["vehicle_meta"]["preset_cameras"]["右侧"]
            for params in ({"view": "右侧"}, {"camera": camera}):
                st, _, reply = _dispatch(handler_cls, "POST", "/api/placement/recommend", params)
                assert st == 200 and json.loads(reply)["recommendations"][0]["valid"], reply
            for bad in ([], [0, 100, 0, 1, 0, 120], [0, 0, 0, 1, 0, 0], ["x"] * 6):
                st, _, reply = _dispatch(handler_cls, "POST", "/api/placement/recommend", {"camera": bad})
                assert st == 400 and "camera" in json.loads(reply)["error"]
            assert boot["language_preference"] == "auto" and boot["language"] in ("en", "zh")
            st, _, saved = _dispatch(handler_cls, "POST", "/api/settings/update", {"language": "en"})
            assert st == 200 and json.loads(saved)["language"] == "en"
            st, _, _ = _dispatch(handler_cls, "POST", "/api/settings/update",
                                 {"language": "zh", "game_path": str(tmp / "not-a-game")})
            assert st == 400
            st, _, prefs = _dispatch(handler_cls, "GET", "/api/bootstrap")
            assert st == 200 and json.loads(prefs)["language_preference"] == "en"
            face_count = boot["vehicle_meta"]["face_count"]
            assert face_count > 10000

            st, _, g_bytes = _dispatch(handler_cls, "GET", "/api/model/geometry.bin")
            assert st == 200 and len(g_bytes) == face_count * 3 * 11 * 4

            st, _, b_bytes = _dispatch(handler_cls, "GET", "/api/model/blocks.bin")
            assert st == 200 and len(b_bytes) == face_count * 2 * 4

            # 3. Template & base rivet detail textures
            st, _, t_bytes = _dispatch(handler_cls, "GET", "/api/texture/template/0")
            assert st == 200 and t_bytes[:4] == b"\x89PNG"
            st, _, d_bytes = _dispatch(handler_cls, "GET", "/api/texture/detail/0")
            assert st == 200 and d_bytes[:4] == b"\x89PNG"

            # 4. Face inspection, smart selection & fast scope mask
            st, _, finfo_bytes = _dispatch(handler_cls, "POST", "/api/model/face_info", {"face": 100})
            finfo = json.loads(finfo_bytes.decode("utf-8"))
            assert st == 200 and "mesh" in finfo
            paintable_face = int(next(i for i, p in enumerate(state.model.part) if p >= 0))
            st, _, smart_bytes = _dispatch(handler_cls, "POST", "/api/model/smart_select", {"face": paintable_face})
            smart = json.loads(smart_bytes.decode("utf-8"))
            assert st == 200 and smart["paintable"] is True and len(smart["plans"]) >= 1
            st, _, mask_bytes = _dispatch(
                handler_cls,
                "POST",
                "/api/model/scope_mask",
                {"scope_chain": [[smart["panel_scope"]]], "include_uv_masks": False},
            )
            mask_res = json.loads(mask_bytes.decode("utf-8"))
            assert st == 200 and mask_res["face_count"] > 0 and mask_res["protected_uv_masks"] == {}

            # 5. Parametric text rendering + cached PNG fetch
            st, _, p_bytes = _dispatch(
                handler_cls,
                "POST",
                "/api/parametric/render",
                {"kind": "text", "spec": {"text": "第78旅", "size": 100, "fill": "#A4DFCF", "plate": True}},
            )
            p_res = json.loads(p_bytes.decode("utf-8"))
            st, _, p_img = _dispatch(handler_cls, "GET", p_res["url"])
            assert st == 200 and p_img[:4] == b"\x89PNG"

            # 6. Load legacy 21-layer 明昼试验机.json, bake GPU proof, and save self-contained .livery bundle
            st, _, load_bytes = _dispatch(
                handler_cls, "POST", "/api/project/load", {"path": "builtin:daylight"}
            )
            loaded = json.loads(load_bytes.decode("utf-8"))
            assert st == 200 and len(loaded["project"]["nodes"]) == 21, loaded.get("error", st)

            st, _, proof_bytes = _dispatch(
                handler_cls, "POST", "/api/bake/proof", {"project": loaded["project"]}
            )
            proof_res = json.loads(proof_bytes.decode("utf-8"))
            assert st == 200 and proof_res["ok"] is True and "plz_05_turret" in proof_res["parts"]

            st, _, save_bytes = _dispatch(
                handler_cls, "POST", "/api/project/save", {"path": str(tmp / "daybreak_v3")}
            )
            saved = json.loads(save_bytes.decode("utf-8"))
            assert st == 200 and Path(saved["bundle_dir"]).is_dir()

            # A ZIP is a copy of the current edit, never a save or a replacement on open.
            source = Path(saved["bundle_dir"])
            original = (source / "project.json").read_bytes()
            marker = source / "notes.txt"
            marker.write_text("keep me")
            archive = source.with_suffix(".livery.zip")
            edited = dict(saved["project"], name="未保存的修改")
            st, _, reply = _dispatch(handler_cls, "POST", "/api/project/export_bundle_zip",
                                     {"project": edited, "zip_path": str(archive)})
            assert st == 200, reply
            for _ in range(2):
                copy, folder, _ = engine_server.project_v3.load_project_v3(archive)
                assert copy["name"] == edited["name"] and folder != source
                assert not (folder / marker.name).exists()
                assert all(not asset["missing"] for asset in copy["assets"].values())
            assert (source / "project.json").read_bytes() == original and marker.read_text() == "keep me"

            # 7. Live Agent batch proposal -> poll -> accept!
            rev = saved["revision"]
            prop = state._handle_live_rpc(
                "propose_batch",
                {
                    "expected_revision": rev,
                    "reason": "添加测试车牌文字层",
                    "operations": [
                        {
                            "op": "add_text",
                            "view": "车尾",
                            "width": 180,
                            "text_spec": {"text": "武-A05", "size": 90, "plate": True},
                        }
                    ],
                },
            )
            st, _, poll_bytes = _dispatch(handler_cls, "GET", "/api/live/poll")
            polled = json.loads(poll_bytes.decode("utf-8"))
            assert polled["session_id"] == boot["session_id"]
            assert polled["pending_proposal"]["id"] == prop["id"]

            st, _, acc_bytes = _dispatch(
                handler_cls, "POST", "/api/live/respond", {"proposal_id": prop["id"], "decision": "accept"}
            )
            accepted = json.loads(acc_bytes.decode("utf-8"))
            assert st == 200 and len(accepted["project"]["nodes"]) == 22

            # The model receives editable metadata. A proposal is only committed after local approval.
            path = "/api/agent/propose"
            payload = {"prompt": "把刚添加的编号隐藏", "expected_revision": accepted["revision"]}
            node_id = accepted["project"]["nodes"][-1]["id"]
            result = {"summary": "隐藏编号", "operations": [{"op": "update_node", "id": node_id,
                                                          "changes": {"visible": False}}]}
            with patch.object(engine_server.studio_model, "generate_proposal", return_value=result) as generate:
                st, _, _ = _dispatch(handler_cls, "POST", path, payload, origin="https://unrelated.example")
                assert st == 403
                generate.assert_not_called()
                st, _, proposal = _dispatch(handler_cls, "POST", path, payload)
                assert st == 200, proposal
                proposal = json.loads(proposal)["proposal"]
                ctx = generate.call_args.args[1]
                assert ctx["vehicle"] == "PLZ-05" and ctx["layers"][-1]["id"] == node_id
                assert "project" not in ctx and "source_path" not in json.dumps(ctx)
                assert proposal["preview_project"]["nodes"][-1]["visible"] is False
                assert state.project["nodes"][-1]["visible"] is True
                st, _, _ = _dispatch(handler_cls, "POST", path, payload)
                assert st == 400 and generate.call_count == 1
                st, _, sync = _dispatch(handler_cls, "POST", "/api/project/sync", {"project": state.project})
                assert st == 200 and json.loads(sync)["revision"] == accepted["revision"]
                st, _, _ = _dispatch(handler_cls, "POST", "/api/live/respond",
                                     {"proposal_id": proposal["id"], "decision": "reject"})
                assert st == 200 and state.project["nodes"][-1]["visible"] is True

            # An edit while the provider is working invalidates its reply.
            def respond_after_selection_change(prompt: str, context: dict) -> dict:
                _dispatch(handler_cls, "POST", "/api/project/sync", {"selected_node": node_id})
                return result

            with patch.object(engine_server.studio_model, "generate_proposal", side_effect=respond_after_selection_change):
                st, _, err = _dispatch(handler_cls, "POST", path, {"prompt": payload["prompt"]})
                assert st == 400 and "已变化" in json.loads(err)["error"]
                assert state.pending_proposal is None and not state.model_request_in_flight

        finally:
            if state.endpoint:
                state.endpoint.close()

    print("PASS: Web dist, model binary streams, GPU proof, v3 save, live and custom model proposals, rejection and stale selection")


if __name__ == "__main__":
    run_e2e()
