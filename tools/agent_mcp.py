"""Local MCP tools for inspecting and painting a saved studio project."""
import io
import json
from pathlib import Path
from typing import Annotated, Literal

import numpy as np
from mcp.server.fastmcp import FastMCP, Image as MCPImage
from PIL import Image
from pydantic import Field

import agent_project
import agent_regions
import live_transport
import ops_v3
import placement_score
import project_v3
from projection import ROOT, Model, Vehicle, block_union, read_project
from skin_studio import export_project


PageSize = Annotated[int, Field(ge=1, le=100)]
Direction = Literal["顶面", "底面", "左侧面", "右侧面", "前向面", "后向面"]
View = Literal["车首", "车尾", "车顶", "左侧", "右侧", "右前斜视", "左后斜视"]


def _image(picture):
    picture.thumbnail((900, 540))
    buffer = io.BytesIO()
    picture.save(buffer, format="PNG")
    return MCPImage(data=buffer.getvalue(), format="png")


def serve(output_dir=None):
    out = Path(output_dir or ROOT / "export/agent").resolve()
    server = FastMCP("livery-studio", instructions=(
        "Read a saved painting project or choose a prepared vehicle. Use returned scope IDs, inspect "
        "geometry and UV overlap, then edit a new JSON with the source revision. Outputs use output_dir."))

    def output_path(name):
        path = (out / name).resolve()
        if not path.is_relative_to(out) or path == out:
            raise ValueError("输出路径须在指定的 Agent 输出目录内")
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def layout(project):
        plan = read_project(ROOT / project)
        return Model(Vehicle(plan.get("vehicle", "plz05")))

    @server.tool()
    def live_windows() -> dict:
        """Discover running local studio editors with live collaboration enabled. Choose the user's window ID."""
        return {"windows": live_transport.list_sessions()}

    @server.tool()
    def live_selection(session_id: str) -> dict:
        """Read the current on-screen selection, unsaved groups, revision and last proposal result."""
        return live_transport.call_session(session_id, "state", {})

    @server.tool()
    def live_analyze(session_id: str, expected_revision: str) -> dict:
        """Analyze the clicked surface, adjacent panels, mirror and shared UVs; return anchored group choices."""
        current = live_selection(session_id)
        if current["revision"] != expected_revision:
            raise ValueError("选区或工程已变化，请重新读取窗口")
        if not current["scope"]:
            raise ValueError("请先在工作室点选一个面板或 UV 岛")
        advice = agent_regions.selection_advice(Model(Vehicle(current["vehicle"])),
                                                 current["scope"], current["groups"])
        if live_selection(session_id)["revision"] != expected_revision:
            raise ValueError("分析期间选区或工程已变化，请重新读取窗口")
        return dict(advice, revision=expected_revision, scope=current["scope"], vehicle_name=current["vehicle_name"])

    @server.tool()
    def live_propose(session_id: str, expected_revision: str, name: str, members: list[str],
                     reason: str = "", decal: dict | None = None, request_id: str | None = None) -> dict:
        """Send a pending group edit to that window. Only the artist's local confirmation applies it.
        Use exact panel/UV IDs. Optional decal keys: asset (local image), view, width, angle.
        For a retry reuse request_id. Poll live_selection for the result; do not approve remotely."""
        params = dict(expected_revision=expected_revision, name=name, members=members, reason=reason)
        if request_id is not None:
            params["request_id"] = request_id
        if decal is not None:
            if not isinstance(decal.get("asset"), str) or not decal["asset"]:
                raise ValueError("贴花需要本地素材路径")
            params["decal"] = dict(decal, asset=str((ROOT / decal["asset"]).resolve()))
        return live_transport.call_session(session_id, "propose", params)

    @server.tool()
    def list_vehicles() -> dict:
        """List already prepared vehicle configs; returns absolute paths accepted by new_project."""
        configs = sorted((ROOT / "vehicles").glob("*.json"))
        configs += sorted((ROOT / "work/white_model_cache/vehicles").glob("*/vehicle.json"))
        vehicles, invalid = [], []
        for path in configs:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                vehicles.append({"name": data["name"], "vehicle": str(path),
                                 "category": data.get("category")})
            except (OSError, ValueError, TypeError, KeyError) as error:
                invalid.append({"vehicle": str(path), "error": str(error)})
        return {"vehicles": vehicles, "invalid": invalid, "output_dir": str(out)}

    @server.tool()
    def new_project(vehicle: str, output: str) -> dict:
        """Create an editable empty JSON for a listed vehicle or the user's local vehicle config path."""
        return agent_project.new_project(vehicle, output_path(output))

    @server.tool()
    def inspect_project(project: str) -> dict:
        """Read a saved JSON: vehicle, layers with zero-based index, named groups and source revision."""
        return agent_project.inspect_project(ROOT / project)

    @server.tool()
    def list_regions(project: str, kind: Literal["面板", "UV岛", "材质", "网格"] = "面板",
                     material: str | None = None, mesh: str | None = None,
                     offset: int = 0, limit: PageSize = 50) -> dict:
        """Page actual editable regions. Use bare material/mesh names as filters and exact scope IDs for edits."""
        return agent_regions.list_regions(layout(project), kind=kind, material=material, mesh=mesh,
                                          offset=offset, limit=limit)

    @server.tool()
    def suggest_regions(project: str, direction: Direction | None = None, material: str | None = None,
                        mesh: str | None = None, limit: PageSize = 10) -> dict:
        """Suggest panels by measured surface area, filtered by local normal direction, mesh and material."""
        return agent_regions.suggest_regions(layout(project), direction=direction, material=material,
                                            mesh=mesh, limit=limit)

    @server.tool()
    def describe_region(project: str, scope: str | list[str], offset: Annotated[int, Field(ge=0)] = 0,
                        limit: PageSize = 50) -> dict:
        """Explain geometry, mirror evidence and shared texels. Page each relation; counts are totals."""
        facts = agent_regions.describe_region(layout(project), scope)
        keys = ("panels", "uv_islands", "materials", "meshes", "adjacent_panels")
        facts["counts"] = {key: len(facts[key]) for key in keys}
        facts["shared_uv_behavior"] = ("选区成员组合会屏蔽区外共享纹素"
                                       if isinstance(scope, list) else "单一范围会一同改变使用共享纹素的表面；要保护区外，请建立命名组合")
        for key in keys:
            facts[key] = facts[key][offset:offset + limit]
        return facts

    @server.tool()
    def preview_region(project: str, scope: str | list[str], view: View = "右前斜视") -> MCPImage:
        """Return an assembled-vehicle PNG; the visible selected geometry is teal. Try another view if occluded."""
        model = layout(project)
        scope = block_union(scope) if isinstance(scope, list) else scope
        selected = model.scoped_faces(scope)
        _, faces, white = model.view(view)
        visible = np.isin(faces, selected[model.part[selected] >= 0])
        if not visible.any():
            raise ValueError("此视角没有可见的选区像素，请换视角或重新选区")
        rgb = np.array(white)
        rgb[visible] = (rgb[visible] * [0.34, 0.88, 0.78]).astype(np.uint8)
        return _image(Image.fromarray(rgb))

    @server.tool()
    def apply_edits(project: str, output: str, operations: list[dict], expected_revision: str) -> dict:
        """Apply ordered edits to a new JSON. Use revision from inspect_project. Operations:
        create_group {op,name,members:[panel/UV IDs]}; assign_scope {op,index,group OR scope,view?};
        supplying view refits and recenters the layer on its new target, omitting it preserves projection;
        set_layer {op,index,changes:{x,y,width,angle,mirror,opacity (tiles only)}};
        add_decal {op,asset,group OR scope,view,width?,angle?,x?,y?,mirror?}.
        Positions and widths use the 1600x960 projection canvas; omit both x and y to place on a paintable face.
        view is one of 右侧/左侧/车顶/车首/车尾/右前斜视/左后斜视. Source project is preserved."""
        return agent_project.apply_edits(ROOT / project, output_path(output), operations, expected_revision)

    @server.tool()
    def bake_project(project: str, output: str) -> dict:
        """Bake a saved project to a new directory. Return actual readback previews and the game skin folder."""
        plan = read_project(ROOT / project)
        model = Model(Vehicle(plan.get("vehicle", "plz05")))
        dest = output_path(output)
        export_project(model, plan["layers"], dest, plan.get("groups"), plan.get("active_group"))
        skin = next(path.parent for path in dest.glob("*/*.blk"))
        return {"directory": str(dest), "skin": str(skin),
                "previews": [str(path) for path in sorted(dest.glob("回贴_*.png"))]}

    @server.tool()
    def read_proof(path: str) -> MCPImage:
        """Display a baked PNG from bake_project.previews in the client."""
        file = (out / path).resolve()
        if not file.is_relative_to(out) or not file.match("回贴_*.png"):
            raise ValueError("请选择当前 Agent 输出目录内的回贴 PNG")
        with Image.open(file) as proof:
            return _image(proof.convert("RGB"))

    @server.tool()
    def new_project_v3(vehicle: str, output: str, name: str = "未命名涂装") -> dict:
        """Create a self-contained vehicle-studio-3 .livery bundle directory."""
        proj = project_v3.create_empty_v3(vehicle, name=name)
        bundle, rev = project_v3.save_project_v3(proj, output_path(output))
        return {"bundle": str(bundle), "revision": rev, "format": project_v3.FORMAT_V3}

    @server.tool()
    def inspect_project_v3(project: str) -> dict:
        """Inspect a v3 .livery bundle or legacy v1/v2 JSON upgraded in-memory, returning full node tree & revision."""
        data, bundle_dir, rev = project_v3.load_project_v3(ROOT / project)
        return {
            "project": str((ROOT / project).resolve()),
            "bundle_dir": str(bundle_dir) if bundle_dir else None,
            "revision": rev,
            "data": data,
        }

    @server.tool()
    def apply_edits_v3(project: str, output: str, operations: list[dict], expected_revision: str) -> dict:
        """Apply ordered v3 operations (folders, decals, tiles, fill_recolor, text, shape, material, bookmarks)
        to a new self-contained .livery bundle."""
        data, src_bundle, rev = project_v3.load_project_v3(ROOT / project)
        if rev != expected_revision:
            raise ValueError("源工程修订号已变化，请重新调用 inspect_project_v3 获取最新 revision")
        model = Model(Vehicle(data["vehicle"]))
        updated, touched = ops_v3.apply_v3_operations(data, operations, model, bundle_dir=src_bundle)
        dest_bundle, new_rev = project_v3.save_project_v3(updated, output_path(output))
        return {
            "bundle": str(dest_bundle),
            "revision": new_rev,
            "touched_nodes": touched,
            "applied": len(operations),
        }

    @server.tool()
    def bake_project_v3(project: str, output: str, include_showcase: bool = False) -> dict:
        """GPU-bake a v3 (or legacy) project at native or 4K resolution with PBR _n synthesis and readback proofs."""
        try:
            import delivery_v3
        except ModuleNotFoundError as error:
            if error.name == "moderngl":
                raise RuntimeError("v3 GPU 烘焙需要 moderngl，请运行 python -m pip install -r requirements-agent.txt") from None
            raise
        data, bundle_dir, _ = project_v3.load_project_v3(ROOT / project)
        model = Model(Vehicle(data["vehicle"]))
        dest = output_path(output)
        return delivery_v3.export_skin_package(
            model, data, dest, bundle_dir=bundle_dir, include_proofs=True, include_showcase=include_showcase
        )

    @server.tool()
    def score_placement(
        project: str,
        scope: str | list[str] = "",
        view: View = "右侧",
        x: float | None = None,
        y: float | None = None,
        width: float = 240.0,
        height: float = 240.0,
        angle: float = 0.0,
        focus_box: list[float] | None = None,
    ) -> dict:
        """Score a candidate placement for focus-area occlusion, flatness, UV seam intrusion, shared texels & PPI."""
        data, _, _ = project_v3.load_project_v3(ROOT / project)
        model = Model(Vehicle(data["vehicle"]))
        fbox = tuple(focus_box) if focus_box and len(focus_box) == 4 else (0.25, 0.10, 0.75, 0.48)
        return placement_score.score_placement(
            model,
            scope=scope,
            groups=data.get("groups", {}),
            view=view,
            x=x,
            y=y,
            width=width,
            height=height,
            angle=angle,
            focus_box=fbox,
            bake_resolution=data.get("bake_resolution", "native"),
        )

    @server.tool()
    def recommend_clean_placements(
        project: str,
        direction: Direction = "右侧面",
        material: str | None = None,
        mesh: str | None = None,
        width: float = 240.0,
        height: float = 240.0,
        top_k: int = 5,
    ) -> dict:
        """Rank top clean armor/fuselage panels in `direction` by multi-view cleanliness & UV continuity."""
        data, _, _ = project_v3.load_project_v3(ROOT / project)
        model = Model(Vehicle(data["vehicle"]))
        return placement_score.recommend_clean_placements(
            model,
            direction=direction,
            material=material,
            mesh=mesh,
            width=width,
            height=height,
            bake_resolution=data.get("bake_resolution", "native"),
            top_k=top_k,
        )

    @server.tool()
    def live_propose_batch(
        session_id: str,
        expected_revision: str,
        operations: list[dict],
        reason: str = "",
        request_id: str | None = None,
    ) -> dict:
        """Propose a multi-step v3 operation batch to an open workbench window for live preview and undoable commit."""
        params: dict = {"expected_revision": expected_revision, "operations": operations, "reason": reason}
        if request_id is not None:
            params["request_id"] = request_id
        return live_transport.call_session(session_id, "propose_batch", params)

    @server.tool()
    def live_capture(session_id: str) -> MCPImage:
        """Capture the current live 3D/UV viewport PNG directly from an open workbench window."""
        import base64

        res = live_transport.call_session(session_id, "capture", {})
        png_bytes = base64.b64decode(res["png_base64"])
        with Image.open(io.BytesIO(png_bytes)) as img:
            return _image(img.convert("RGB"))

    server.run(transport="stdio")
