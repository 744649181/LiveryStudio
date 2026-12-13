"""DDS round trips through the workbench, a two-panel GPU bake and a disposable UserSkins."""
import base64
import io
import json
import os
from pathlib import Path
import struct
import tempfile
from threading import Lock
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import quote
from zipfile import ZipFile

from PIL import Image

import delivery_v3
import engine_server
import project_v3
from dds_texture import open_texture, texture_size
from gpu_baker import GPUBaker, _find_normal_map_source
from projection import ROOT, Model, Vehicle
from studio_game_actions import prepare_community_skin, texture_rules
from studio_preferences import save_settings
from test_engine_server_e2e import _dispatch


def check_dx10(root):
    # Equivalent legacy and DX10 blocks must produce identical color bytes.
    original = Image.new("RGBA", (16, 12), (49, 183, 235, 191))
    original.paste((25, 6, 17, 0), (0, 0, 4, 4))
    path = root / "dx10.dds"
    for dxgi, codec in ((72, "DXT1"), (75, "DXT3"), (78, "DXT5"), (87, None), (91, None), (88, None)):
        original.save(path, pixel_format=codec)
        with Image.open(path) as ref:
            expected = ref.convert("RGB" if dxgi == 88 else "RGBA")
        data = bytearray(path.read_bytes())
        struct.pack_into("<I4s5I", data, 80, 4, b"DX10", 0, 0, 0, 0, 0)
        data[128:128] = struct.pack("<5I", dxgi, 3, 0, 1, 0)
        path.write_bytes(data)
        assert texture_size(path) == original.size
        with open_texture(path) as decoded:
            assert decoded.mode == expected.mode and decoded.tobytes() == expected.tobytes(), dxgi
    print("PASS DX10 BC1/2/3 sRGB, BGRA8, BGRA8 sRGB and BGRX8 library scan and decode")


def check_assets(root, project):
    save_settings(language="zh", personal_assets_dir=root / "library")
    state = SimpleNamespace(project=project, bundle_dir=root / "art.livery", lock=Lock(), version=0, revision=lambda: "rev")
    handler = engine_server.make_handler(state, None)

    def request(route, payload=None, status=200, **options):
        code, headers, data = _dispatch(handler, "GET" if payload is None else "POST", "/api/" + route, payload, **options)
        assert code == status, (route, code, data[:300])
        if headers["content-type"] == "image/png":
            return Image.open(io.BytesIO(data)).convert("RGBA")
        return json.loads(data)

    folder = root / "batch"
    folder.mkdir()
    original = folder / "颜色.DDS"
    request("asset/import_path", {"path": str(original)}, 400)
    assert not project["assets"]
    image = Image.new("RGBA", (64, 48), (13, 23, 51, 0))
    image.paste((201, 86, 24, 127), (12, 10, 51, 35))
    image.paste((17, 177, 235, 255), (18, 14, 45, 30))
    image.save(original)
    raw = original.read_bytes()
    asset = request("asset/import_path", {"path": str(original)})["asset"]
    aid = asset["id"]
    assert request("texture/asset/" + aid).tobytes() == image.tobytes()
    request("personal_assets/save", {"asset_id": aid})
    assert (root / "library" / original.name).read_bytes() == raw
    assert request("texture/personal?path=" + quote(original.name)).tobytes() == image.tobytes()
    for codec in ("DXT1", "DXT3", "DXT5", "BC3"):
        image.save(folder / f"{codec}.dds", pixel_format=codec)
    image.save(folder / "other.png")
    (folder / "fake.dds").write_bytes((folder / "other.png").read_bytes())
    (folder / "short.dds").write_bytes(raw[:135])
    bad = bytearray((folder / "DXT5.dds").read_bytes())
    bad[84:88] = b"ZZZZ"
    (folder / "unknown.dds").write_bytes(bad)
    (root / "library" / "unknown.dds").write_bytes(bad)
    (root / "library" / "short.dds").write_bytes(raw[:-1])
    (root / "library" / "short-dxt.dds").write_bytes((folder / "DXT1.dds").read_bytes()[:-1])
    cubemap = bytearray(raw)
    struct.pack_into("<I", cubemap, 112, 0x200)
    (folder / "cube.dds").write_bytes(cubemap)
    array = bytearray((folder / "BC3.dds").read_bytes())
    struct.pack_into("<I", array, 140, 2)
    (folder / "array.dds").write_bytes(array)
    res = request("asset/import_folder", {"folder": str(folder), "save_to_personal": True})
    assert res["count"] == 6 and len(res["failures"]) == 5, res["failures"]
    assert len(res["personal_assets"]) == 7
    upload = {"name": "drag.DDS", "data_base64": base64.b64encode(raw).decode()}
    assert request("asset/upload", upload)["asset"]["id"] == aid
    request("asset/upload", dict(upload, data_base64=base64.b64encode(bad).decode()), 400)
    request("asset/relink", {"asset_id": aid, "path": str(folder / "short.dds")}, 400)
    assert project["assets"][aid] == asset
    params = {"asset_id": aid}
    for channel, expected in (("rgba", image), ("rgb", image.convert("RGB")), ("alpha", image.getchannel("A"))):
        preview = request("asset/refine_preview", dict(params, channel=channel))
        with Image.open(io.BytesIO(base64.b64decode(preview["preview_b64"]))) as im:
            assert im.tobytes() == expected.tobytes()
    out = root / "single.dds"
    export = dict(params, destination=str(out))
    request("asset/export_dds", export, 403, origin="https://outside.invalid")
    request("asset/export_dds", dict(export, destination=str(original)), 400)
    request("asset/export_dds", dict(export, destination=str(root / "bad.png")), 400)
    assert not out.exists() and original.read_bytes() == raw
    for mode, alpha in (("invert", 128), ("opaque", 255)):
        request("asset/export_dds", dict(export, alpha_mode=mode))
        with Image.open(out) as saved:
            assert saved.getpixel((12, 10)) == (201, 86, 24, alpha)
            assert saved.getpixel((0, 0)) == (13, 23, 51, 255)
    request("asset/export_dds", dict(export, channel="alpha"))
    with Image.open(out) as saved:
        assert saved.format == "DDS" and saved.tobytes() == image.tobytes()
    request("asset/export_dds", dict(export, auto_trim=True))
    with Image.open(out) as saved:
        assert saved.size == (47, 33) and saved.getpixel((4, 4)) == (201, 86, 24, 127)
    applied = request("asset/refine_apply", dict(params, auto_trim=True, save_to_personal=True))["asset"]
    assert applied["name"].endswith(".dds") and applied["width"] == 47
    assert request("texture/asset/" + applied["id"]).getpixel((4, 4))[3] == 127
    assert len(list((state.bundle_dir / "assets").glob("*_refined.dds"))) == 1
    replaced = request("asset/refine_apply", dict(params, alpha_mode="invert", replace=True))["asset"]
    assert replaced["id"] == aid
    reimport = request("asset/import_path", {"path": str(original)})["asset"]
    assert reimport["id"] != aid and request("texture/asset/" + aid).getpixel((12, 10))[3] == 128
    aid = reimport["id"]
    assert original.read_bytes() == raw
    project["texture_format"] = "dds"
    project["nodes"] = [dict(kind="decal", asset_id=aid, x=500, y=480, width=540, view="右侧", material={"mode": "metal"})]
    saved_dir, _ = project_v3.save_project_v3(project, state.bundle_dir, source_bundle=state.bundle_dir)
    original.rename(folder / "moved.dds")
    reopened, _, _ = project_v3.load_project_v3(saved_dir)
    assert reopened["texture_format"] == "dds"
    assert project_v3.resolve_asset_image(reopened, aid, saved_dir).tobytes() == image.tobytes()
    print("PASS DDS input, preview, upload, mixed batch, library, refinement, source protection and bundle reopen")
    return reopened, saved_dir


def run(root):
    check_dx10(root)
    example = ROOT / "community/livery-studio/examples"
    blk = root / "two-panels.blk"
    blk.write_text('replace_tex { from:t="sheet*" to:t="sheet.TGA" }\n'
                   'replace_tex { from:t="panel_camo*" to:t="panel_camo.tga" }\n')
    base = Image.new("RGBA", (256, 128), (40, 50, 70, 173))
    base.save(root / "sheet.TGA")
    Image.new("RGBA", (16, 16), (44, 0, 8, 0)).save(root / "panel_camo.tga")
    Image.new("RGBA", base.size, (77, 137, 10, 211)).save(root / "sheet_n.dds")
    config = dict(model=str(example / "two-panels.obj"), template=str(root), blk=str(blk), name="Panels")
    project = project_v3.create_empty_v3(config)
    project.pop("texture_format")
    assert project_v3.validate_v3(project)["texture_format"] == "tga"
    project, bundle = check_assets(root, project)
    model = Model(Vehicle(config))
    baker = GPUBaker(model)
    for fmt in ("tga", "dds", "dds_dxt5"):
        skin = root / fmt
        project["texture_format"] = fmt
        proof = baker.bake_v3(project, skin, bundle_dir=bundle)
        mapping = {f["to"] for _, f in texture_rules((skin / blk.name).read_text())}
        assert mapping == {f.name for f in skin.iterdir() if f.suffix != ".blk"}
        suffix = ".tga" if fmt == "tga" else ".dds"
        assert len(mapping) == 3 and all(name.lower().endswith(suffix) for name in mapping)
        with Image.open(skin / ("sheet.TGA" if fmt == "tga" else "sheet.dds")) as tex, Image.open(skin / ("sheet_n" + suffix)) as normal:
            assert tex.tobytes() == proof["sheet"].tobytes()
            assert tex.getchannel("R").getextrema()[1] > 60
            assert normal.getchannel("G").getextrema() == (137, 137)
            assert normal.getchannel("A").getextrema() == (211, 211)
            assert normal.getchannel("B").getextrema()[1] > 10
            if fmt == "tga":
                reference = tex.tobytes(), normal.tobytes()
            elif fmt == "dds":
                assert (tex.tobytes(), normal.tobytes()) == reference
            else:
                data = (skin / "sheet.dds").read_bytes()
                assert data[84:88] == b"DXT5" and struct.unpack_from("<I", data, 20)[0] == len(data) - 128
                assert normal.tobytes() == reference[1]
        with Image.open(skin / ("panel_camo" + suffix)) as aux:
            assert aux.getpixel((0, 0)) == (44, 0, 8, 0)

    archive = root / "skin.zip"
    delivery_v3.export_skin_package(model, project, archive, bundle_dir=bundle, baker=baker)
    with ZipFile(archive) as package:
        assert {Path(name).name for name in package.namelist()} == mapping | {blk.name}
    imported = prepare_community_skin(model.vehicle, archive, root / "cache")
    assert _find_normal_map_source(imported, "sheet")[0] == imported.template / "sheet_n.tga"
    with Image.open(imported.template / "sheet.TGA") as saved:
        assert saved.tobytes() == proof["sheet"].tobytes()
    game = root / "game"
    (game / "content").mkdir(parents=True)
    (game / "aces.vromfs.bin").touch()
    install = delivery_v3.install_skin_hot_reload(model, project, game, bundle_dir=bundle, baker=baker)
    assert set(install["files"]) == mapping | {blk.name}
    print("PASS TGA vs lossless DDS, DXT5 proof, normal G/A, auxiliary maps, BLK, ZIP reimport and mock install")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"WT_LIVERY_STUDIO_SETTINGS": str(Path(tmp) / "settings.json")}):
        run(Path(tmp).resolve())
