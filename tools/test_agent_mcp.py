"""Start the studio over stdio with the official MCP SDK and paint a non-PLZ vehicle."""
import asyncio
import base64
import io
import json
import os
import sys
import tempfile
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from PIL import Image, ImageChops


def fixture(folder):
    Image.new("RGBA", (64, 32), (30, 40, 60, 255)).save(folder / "sheet.tga")
    Image.new("RGBA", (24, 24), (250, 10, 45, 255)).save(folder / "图案.png", compress_level=0)
    (folder / "sample.blk").write_text('replace_tex { from:t="sheet*" to:t="sheet.tga" }', encoding="utf-8")
    (folder / "sample.obj").write_text(
        "o board_a\nusemtl sheet\nv -2 0 1\nv -1 0 1\nv -2 1 1\n"
        "vt 0 0\nvt 0.45 0\nvt 0 1\nf 1/1 2/2 3/3\n"
        "o board_b\nv 1 0 1\nv 2 0 1\nv 1 1 1\n"
        "vt 0.55 0\nvt 1 0\nvt 0.55 1\nf 4/4 5/5 6/6\n", encoding="utf-8")
    config = folder / "样车.json"
    config.write_text(json.dumps(dict(name="MCP paint sample", model="sample.obj", template=".", blk="sample.blk")),
                      encoding="utf-8")
    return config


async def exercise(session, folder, output):
    async def call(name, **arguments):
        result = await session.call_tool(name, arguments)
        assert not result.isError, (name, result.content)
        if result.structuredContent is not None:
            return result.structuredContent
        return json.loads(result.content[0].text)

    await session.initialize()
    names = {tool.name for tool in (await session.list_tools()).tools}
    assert {"list_vehicles", "new_project", "inspect_project", "list_regions", "suggest_regions", "describe_region",
            "preview_region", "apply_edits", "bake_project"} <= names, names
    vehicles = (await call("list_vehicles"))["vehicles"]
    assert vehicles and all(row["vehicle"] and row["name"] for row in vehicles)
    config = fixture(folder)
    new = await call("new_project", vehicle=str(config), output="草稿.json")
    project = new["project"]
    assert Path(project) == output / "草稿.json"
    initial = Path(project).read_bytes()
    inspected = await call("inspect_project", project=project)
    assert inspected["revision"] == new["revision"] and not inspected["layers"]
    listing = await call("list_regions", project=project, kind="面板", mesh="board_a")
    suggested = await call("suggest_regions", project=project, direction="右侧面", mesh="board_a", limit=1)
    assert listing["total"] == suggested["total"] == 1
    scope = listing["items"][0]["scope"]
    assert suggested["items"][0]["scope"] == scope
    region = await call("describe_region", project=project, scope=scope)
    assert region["faces"] == 1 and region["uv_coverage"]["sheet"]["shared_with_outside_texels"] == 0
    preview = await session.call_tool("preview_region", {"project": project, "scope": scope, "view": "右侧"})
    assert not preview.isError, preview.content
    picture = next(item for item in preview.content if item.type == "image")
    assert picture.mimeType == "image/png"
    with Image.open(io.BytesIO(base64.b64decode(picture.data, validate=True))) as image:
        image.verify()

    operations = [dict(op="add_decal", asset=str(folder / "图案.png"), scope=scope, view="右侧", width=400)]
    edits = dict(project=project, expected_revision=new["revision"], operations=operations)
    forbidden = folder / "越界.json"
    for target in ("../越界.json", str(forbidden)):
        rejected = await session.call_tool("apply_edits", dict(edits, output=target))
        assert rejected.isError and not forbidden.exists()
    changed = await call("apply_edits", output="修改.json", **edits)
    after = await call("inspect_project", project=changed["project"])
    assert after["layers"][0]["scope"] == scope and after["revision"] != inspected["revision"]
    assert Path(project).read_bytes() == initial
    package = await call("bake_project", project=changed["project"], output="成品")
    assert Path(package["directory"]) == output / "成品" and package["previews"]
    assert all(Path(preview).is_file() for preview in package["previews"])
    proof = await session.call_tool("read_proof", {"path": package["previews"][0]})
    assert not proof.isError and any(item.type == "image" and item.mimeType == "image/png" for item in proof.content)
    skin = Path(package["skin"])
    assert (skin / "sample.blk").read_bytes() == (folder / "sample.blk").read_bytes()
    with Image.open(skin / "sheet.tga") as baked, Image.open(folder / "sheet.tga") as original:
        change = ImageChops.difference(baked.convert("RGB"), original.convert("RGB"))
        bounds = change.getbbox()
        assert bounds and bounds[2] <= 32 and baked.size == (64, 32), bounds
        assert any(color == (250, 10, 45) for _, color in baked.convert("RGB").getcolors(64 * 32))
    asset = folder / "图案.png"
    previous = asset.stat()
    blue = (12, 35, 228)
    Image.new("RGBA", (24, 24), (*blue, 255)).save(asset, compress_level=0)
    os.utime(asset, ns=(previous.st_atime_ns, previous.st_mtime_ns))
    assert asset.stat().st_size == previous.st_size
    fresh = await call("bake_project", project=changed["project"], output="换图成品")
    with Image.open(Path(fresh["skin"]) / "sheet.tga") as updated:
        colors = {color for _, color in updated.convert("RGB").getcolors(64 * 32)}
        assert blue in colors and (250, 10, 45) not in colors, "same-path artwork was stale in the running server"
    return scope, bounds


async def check(plugin=None):
    studio = Path(plugin).resolve() / "server.py" if plugin else Path(__file__).resolve().parents[1] / "studio.py"
    with tempfile.TemporaryDirectory(prefix="涂装 MCP ") as temporary:
        folder = Path(temporary).resolve()
        output = folder / "输出"
        output.mkdir()
        server = StdioServerParameters(command=sys.executable,
                                       args=["-X", "utf8", str(studio), *([] if plugin else ["--mcp"]), "--output-dir", str(output)],
                                       cwd=folder)
        async with stdio_client(server) as (reader, writer):
            async with ClientSession(reader, writer) as session:
                scope, bounds = await exercise(session, folder, output)
    print(f"OK - MCP stdio client painted {scope}; changed texture bounding box {bounds}")


if __name__ == "__main__":
    asyncio.run(check(*sys.argv[1:]))
