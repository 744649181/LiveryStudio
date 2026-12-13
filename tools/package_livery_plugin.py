"""Build the local community marketplace ZIP from an explicit source allowlist."""
import hashlib
import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "community/livery-studio"
PLUGIN = "plugins/livery-studio/"
COMPONENTS = (
    "plugin.json", "mcp.json", ".claude-plugin/plugin.json", "server.py", "README.md",
    "skills/livery-design/SKILL.md", "vehicles/two-panels.json",
    "examples/two-panels.obj", "examples/two-panels.mtl", "examples/two-panels.blk",
    "examples/sheet.tga", "examples/stripe.png", "examples/first-stripe.json",
)
RUNTIME = (
    "requirements-agent.txt", "tools/agent_mcp.py", "tools/agent_project.py",
    "tools/agent_regions.py", "tools/dds_texture.py", "tools/delivery_v3.py", "tools/extract_white_model.py",
    "tools/gpu_baker.py", "tools/live_transport.py", "tools/make_elements.py",
    "tools/ops_v3.py", "tools/parametric_art.py", "tools/placement_score.py",
    "tools/project_v3.py", "tools/projection.py", "tools/skin_studio.py",
    "tools/studio_game_actions.py", "tools/studio_i18n.py", "tools/studio_preferences.py",
    "tools/studio_version.py", "tools/studio_viewport.py", "tools/surface_blocks.py", "tools/uv_map.py",
)


def build(output_dir=ROOT / "release"):
    version = json.loads((SOURCE / "plugin.json").read_text(encoding="utf-8"))["version"]
    output = Path(output_dir) / f"livery-studio-agent-{version}.zip"
    files = {PLUGIN + name: (SOURCE / name).read_bytes() for name in COMPONENTS}
    files.update({PLUGIN + name: (ROOT / name).read_bytes() for name in RUNTIME})
    files["README.md"] = files[PLUGIN + "README.md"]
    entry = {"name": "livery-studio", "source": {"source": "local", "path": "./plugins/livery-studio"},
             "policy": {"installation": "AVAILABLE", "authentication": "ON_INSTALL"},
             "category": "Productivity"}
    catalog = {"name": "livery-community", "plugins": [entry]}
    files[".agents/plugins/marketplace.json"] = json.dumps(catalog, indent=2).encode()
    output.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=output.parent, delete=False) as handle:
        stage = Path(handle.name)
    try:
        with ZipFile(stage, "w") as archive:
            for name, data in sorted(files.items()):
                archive.writestr(ZipInfo(name), data, compress_type=ZIP_DEFLATED)
        with ZipFile(stage) as archive:
            assert set(archive.namelist()) == set(files) and archive.testzip() is None
        stage.replace(output)
    finally:
        stage.unlink(missing_ok=True)
    print(f"{output}\n{len(files)} files, {output.stat().st_size} bytes\nSHA-256 {hashlib.sha256(output.read_bytes()).hexdigest()}")


if __name__ == "__main__":
    build()
