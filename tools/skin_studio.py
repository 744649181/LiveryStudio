"""Vehicle livery studio, white-model exporter and headless UV baker."""
import argparse
import json
import struct
import sys
import tempfile
from pathlib import Path
from studio_version import VERSION


def write_glb(model, path):
    import numpy as np

    binary = bytearray()
    doc = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": []}],
           "nodes": [], "meshes": [], "materials": [], "accessors": [], "bufferViews": []}
    names = model.material_names
    if (model.part < 0).any():
        names = [*names, "accessories"]
    for name in names:
        doc["materials"].append({"name": name, "doubleSided": True, "pbrMetallicRoughness":
                                 {"baseColorFactor": [.88, .88, .88, 1], "metallicFactor": 0}})
    for group, name in enumerate(model.meshes):
        doc["scenes"][0]["nodes"].append(group)
        doc["nodes"].append({"mesh": group, "name": name})
        primitives = []
        doc["meshes"].append({"name": name, "primitives": primitives})
        group_faces = np.flatnonzero(model.group == group)
        for slot in np.unique(model.part[group_faces]):
            faces = group_faces[model.part[group_faces] == slot]
            attributes = {}
            for key, stream in [("POSITION", model.xyz), ("TEXCOORD_0", model.uv)]:
                values = np.ascontiguousarray(stream[faces].reshape(-1, stream.shape[2]), dtype="<f4")
                index = len(doc["accessors"])
                doc["bufferViews"].append({"buffer": 0, "byteOffset": len(binary), "byteLength": values.nbytes})
                doc["accessors"].append({"bufferView": index, "componentType": 5126, "count": len(values),
                                         "type": f"VEC{values.shape[1]}", "min": values.min(0).tolist(),
                                         "max": values.max(0).tolist()})
                attributes[key] = index
                binary.extend(values.tobytes())
            primitives.append({"material": int(slot) if slot >= 0 else len(model.material_names),
                               "attributes": attributes})
    doc["buffers"] = [{"byteLength": len(binary)}]
    text = json.dumps(doc, separators=(",", ":")).encode()
    text += b" " * (-len(text) % 4)
    with tempfile.TemporaryDirectory(dir=path.parent) as stage:
        generated = Path(stage)/path.name
        with generated.open("wb") as output:
            output.write(struct.pack("<4sIII4s", b"glTF", 2, 28 + len(text) + len(binary), len(text), b"JSON"))
            output.write(text)
            output.write(struct.pack("<I4s", len(binary), b"BIN\0"))
            output.write(binary)
        generated.replace(path)


def white_glb_from_obj(source: Path, destination: Path):
    """Export the unpacked geometry and material slots without loading a skin template."""
    from projection import MeshGeometry

    write_glb(MeshGeometry(source), destination)


def export_project(model, layers, destination, groups=None, active_group=None):
    from projection import bake

    destination = Path(destination)
    if destination.exists():
        raise FileExistsError(f"请选择新的导出目录：{destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as stage:
        result = Path(stage) / "result"
        textures = bake(model, layers, result, groups, active_group)
        result.rename(destination)
    return textures


def open_editor(parent, vehicle=None, project=None):
    """Hand the current Tk session to an editor only after the requested project opens."""
    import tkinter as tk
    from tkinter import messagebox
    from studio_preferences import tr

    editor = None
    parent.configure(cursor="watch")
    parent.update_idletasks()
    try:
        from projection import Model, Vehicle, read_project
        from studio_editor import Studio

        data = read_project(project) if project else {}
        config = Vehicle(vehicle or data.get("vehicle", "plz05"))
        model = Model(config)
        editor = tk.Toplevel(parent)
        editor.withdraw()
        studio = Studio(editor, model)
        if project:
            studio.replace_project(config, data["layers"], Path(project), data.get("groups"), data.get("active_group"))
    except Exception as error:
        if editor is not None:
            editor.destroy()
        detail = tr(str(error))
        if isinstance(error, ImportError):
            requirements = Path(__file__).resolve().parents[1] / "requirements-studio.txt"
            detail += f'\n\n{tr("安装编辑器依赖")}\npython -m pip install -r "{requirements}"'
        messagebox.showerror(tr("无法打开涂装工作室"), detail, parent=parent)
        return None
    finally:
        parent.configure(cursor="")
    editor.bind("<Destroy>", lambda event: parent.destroy() if event.widget is editor else None, add=True)
    parent.withdraw()
    editor.deiconify()
    return studio


def main(argv=None, *, default_editor=False):
    parser = argparse.ArgumentParser(description="战争雷霆涂装工作室 · 白模排布与游戏贴图导出")
    parser.add_argument("--version", action="version", version=VERSION)
    gui = parser.add_mutually_exclusive_group()
    gui.add_argument("--editor", action="store_true", help="直接编辑白模")
    gui.add_argument("--pick", action="store_true", help="从本机游戏选择载具")
    gui.add_argument("--project", type=Path, metavar="PLAN", help="打开已有涂装方案 JSON")
    parser.add_argument("--vehicle", help="vehicles/<name>.json 或配置文件路径")
    parser.add_argument("--white-glb", type=Path, help="导出白模 GLB")
    parser.add_argument("--bake", type=Path, metavar="PLAN", help="烘焙方案并回读游戏贴图")
    parser.add_argument("--out", type=Path, help="烘焙输出的新目录")
    gui.add_argument("--mcp", action="store_true", help="Python 版启动本地 MCP stdio 服务，需安装 requirements-agent.txt")
    gui.add_argument("--engine", action="store_true", help="启动本地引擎服务供 Web 工作台连接")
    gui.add_argument("--web", action="store_true", help="启动 WebGL2 智能涂装工作台")
    parser.add_argument("--legacy-tk", action="store_true", help="使用旧版 0.3.0 Tkinter 桌面界面（过渡兜底）")
    parser.add_argument("--port", type=int, default=0, help="--engine / --web 监听端口（默认自动分配空闲回环端口）")
    parser.add_argument("--output-dir", type=Path, help="Agent 新方案及校样目录（默认 export/agent）")
    args = parser.parse_args(argv)
    if args.engine or args.web:
        from engine_server import serve_engine

        return serve_engine(
            port=args.port,
            vehicle=args.vehicle,
            project=args.project,
            open_app=bool(args.web),
        )
    if args.mcp:
        if getattr(sys, "frozen", False):
            parser.error("Win64 工作台可接收外部提案。启动 MCP 服务请使用 Python 发行包，安装 requirements-agent.txt 后运行 start.cmd --mcp。")
        if args.vehicle or args.white_glb or args.bake or args.out:
            parser.error("--mcp 通过工具调用选择车型和方案，仅与 --output-dir 搭配使用")
        try:
            from agent_mcp import serve
        except ModuleNotFoundError as error:
            if error.name == "mcp":
                parser.error("请先运行 python -m pip install -r requirements-agent.txt")
            raise
        serve(args.output_dir)
        return 0
    if args.output_dir:
        parser.error("--output-dir 只用于 --mcp")
    if bool(args.bake) != bool(args.out):
        parser.error("--bake 与 --out 需要同时指定，输出目录应为新目录")
    if (args.editor or args.pick or args.project) and (args.bake or args.white_glb):
        parser.error("界面选项不能与命令行导出同时使用")
    if args.vehicle and (args.pick or args.project):
        parser.error("--pick 或 --project 已确定载具，不能同时指定 --vehicle")
    if args.vehicle and Path(args.vehicle).is_file():
        args.vehicle = Path(args.vehicle).resolve()
    if not args.white_glb and not args.bake:
        if not (args.legacy_tk or args.pick or args.editor or default_editor):
            from engine_server import serve_engine

            return serve_engine(
                port=args.port,
                vehicle=args.vehicle,
                project=args.project,
                open_app=True,
            )
        import tkinter as tk

        window = tk.Tk()
        if args.pick:
            from white_model_dialog import VehiclePicker
            VehiclePicker(window)
        elif args.editor or args.vehicle or args.project or default_editor:
            window.withdraw()
            if not open_editor(window, args.vehicle, args.project):
                window.destroy()
                return 1
        else:
            from studio_home import StartPage
            StartPage(window)
        window.mainloop()
        return 0

    from projection import Model, Vehicle, read_project

    if args.bake and (args.bake.is_dir() or args.bake.name == "project.json" or args.bake.name.endswith(".livery.zip")):
        import delivery_v3
        import project_v3

        v3_data, bdir, _ = project_v3.load_project_v3(args.bake)
        v3_model = Model(Vehicle(args.vehicle or v3_data["vehicle"]))
        delivery_v3.export_skin_package(v3_model, v3_data, args.out, bundle_dir=bdir, include_proofs=True)
        return 0

    project = read_project(args.bake) if args.bake else {}
    vehicle = Vehicle(args.vehicle or project.get("vehicle", "plz05"))
    if args.vehicle and project.get("vehicle") and Vehicle(project["vehicle"]).model != vehicle.model:
        parser.error("方案记录的模型与 --vehicle 不符")
    model = Model(vehicle)
    if args.white_glb:
        write_glb(model, args.white_glb)
    if args.bake:
        export_project(model, project["layers"], args.out, project.get("groups"), project.get("active_group"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(default_editor=True))
