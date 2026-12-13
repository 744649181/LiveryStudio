"""Build the Windows editor and its background worker into one portable folder."""
import os
import platform
import shutil
import sys
from importlib.metadata import distribution
from pathlib import Path

tools_dir = Path(SPECPATH)
root = tools_dir.parent
sys.path.insert(0, str(tools_dir))
from studio_version import VERSION

name = "战争雷霆涂装工作室"
output = Path(DISTPATH) / name
archive = output.parent / f"{name}-{VERSION}-Win64.zip"
python_name = "LiveryStudio-Windows-Python"
python_archive = output.parent / f"{python_name}-{VERSION}.zip"
if sys.platform != "win32" or platform.machine().upper() not in {"AMD64", "X86_64"} or sys.maxsize < 2**32:
    raise SystemExit("请使用 Windows x64 Python 构建此便携版。")
if output.exists() or archive.exists() or python_archive.exists():
    raise SystemExit("输出位置已有便携版，请用 --distpath 指定新的目录。")
web_dist = root / "web/dist"
if not (web_dist / "index.html").is_file():
    raise SystemExit("缺少工作台界面，请先运行 npm --prefix web run build。")

backend = Path(os.getenv("WT_ASSET_EXPLORER") or root / ".tmp_wt/wt-asset-explorer").resolve()
helpers = ["wt_ext_cli.exe", "texconv.exe", "lib/daKernel-dev.dll", "lib/dae_intrinsics.dll"]
binaries = [(str(backend / path), str(Path(path).parent)) for path in helpers]
licenses = [(str(Path(sys.base_prefix) / "LICENSE.txt"), "licenses/Python")]
licenses.append((str(root / "docs/licenses/DirectXTex.txt"), "licenses/DirectXTex"))
for package in ("numpy", "Pillow", "moderngl", "glcontext", "zstandard", "PyInstaller"):
    installed = distribution(package)
    for file in installed.files:
        if "licenses" in file.parts:
            folder = Path(*file.parts[file.parts.index("licenses") + 1:]).parent
            licenses.append((str(installed.locate_file(file)), str(Path("licenses") / package / folder)))
decoder_license = root / ".tmp_wt/wt_ext/LICENSE"
if not decoder_license.is_file():
    decoder_license = root / "docs/licenses/wt_ext.txt"
if decoder_license.is_file():
    licenses.append((str(decoder_license), "licenses/wt_ext"))

entries = [root / "studio.py", tools_dir / "extract_white_model.py"]
a = Analysis(
    [str(path) for path in entries],
    pathex=[str(tools_dir), str(backend), str(backend / "dae_core")],
    hiddenimports=[
        "glcontext.wgl",
        "zstandard.backend_c",
        "engine_server",
        "project_v3",
        "parametric_art",
        "gpu_baker",
        "placement_score",
        "delivery_v3",
        "ops_v3",
        "agent_regions",
        "agent_project",
        "live_transport",
        "make_elements",
        "studio_image_gen",
        "studio_model",
        "studio_autodesign",
        "livery_templates",
    ],
    binaries=binaries, datas=licenses + [(str(backend / "res/unknown.bmp"), "res")],
)
pyz = PYZ(a.pure)

def executable(entry, filename, console):
    # Keep PyInstaller's runtime hooks, then run just this program's entry point.
    scripts = [script for script in a.scripts if Path(script[1]) not in entries or Path(script[1]) == entry]
    icon = "NONE" if console else str(root / "assets/studio_icon.ico")
    return EXE(pyz, scripts, [], exclude_binaries=True, name=filename, console=console, upx=False, icon=icon)

gui = executable(entries[0], name, False)
worker = executable(entries[1], "WTExtract", True)
COLLECT(gui, worker, a.binaries, a.datas, upx=False, name=name)

# These paths are also saved in editable projects. Keep them relative to the EXE.
from projection import Vehicle, read_project

files = {root / "assets/studio-cover.png", root / "assets/studio-home-hero.jpg", root / "assets/studio_icon.png", root / "assets/studio_icon.ico", root / "vehicles/plz05.json"}
if (root / "assets/青玉行云/展厅模板.html").is_file():
    files.add(root / "assets/青玉行云/展厅模板.html")
files.update(p for p in web_dist.rglob("*") if p.is_file())
files.update((root / "assets/elements").rglob("*.png"))
examples = ["明昼试验机", "元素排布示例", "炮塔转角示例", "部件镜像示例", "祀主题示例", "祀与武陵示例", "青玉行云"]
plans = [root / "preview/projection" / (title + ".json") for title in examples]
plans.append(root / "preview/分块/炮塔面板排图示例.json")
for path in plans:
    plan = read_project(path)
    vehicle = Vehicle(plan.get("vehicle", "plz05"))
    files.update([path, vehicle.model, vehicle.model.with_suffix(".mtl"), vehicle.blk])
    files.update(vehicle.template / filename for filename in vehicle.files)
    files.update(root / layer["asset"] for layer in plan["layers"])
for source in files:
    target = output / source.resolve().relative_to(root)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)
(output / "VERSION.txt").write_text(VERSION + "\n", encoding="utf-8")
intro = (root / "docs/便携版使用说明.txt").read_text(encoding="utf-8")
(output / "使用说明.txt").write_text(intro.replace("{VERSION}", VERSION), encoding="utf-8")
shutil.make_archive(str(archive.with_suffix("")), "zip", output.parent, output.name)


# Reuse the same assets and frontend without packaging the native runtime.
from zipfile import ZipFile, ZIP_DEFLATED
modules = """agent_mcp agent_project agent_regions dds_texture delivery_v3 engine_server extract_white_model
gpu_baker live_transport livery_templates make_elements ops_v3 parametric_art placement_score
project_v3 projection skin_studio studio_editor studio_game_actions studio_home studio_i18n
studio_autodesign studio_image_gen studio_live_edit studio_model studio_preferences studio_recycle studio_theme
studio_version studio_viewport studio_window surface_blocks uv_map white_model_dialog wt_vehicle_catalog
wt_vehicle_template""".split()
files.update(tools_dir / f"{module}.py" for module in modules)
files.update(root / f for f in ("studio.py", "start.cmd", "requirements-agent.txt",
                                "requirements-studio.txt", "docs/other_vehicle.md"))
with ZipFile(python_archive, "x", compression=ZIP_DEFLATED) as package:
    for source in sorted(files):
        package.write(source, Path(python_name) / source.relative_to(root))
    package.writestr(f"{python_name}/VERSION.txt", VERSION + "\n")
    guide = (root / "docs/Python版使用说明.txt").read_text(encoding="utf-8")
    package.writestr(f"{python_name}/README.txt", guide.replace("{VERSION}", VERSION))
