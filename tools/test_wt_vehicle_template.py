"""Headless check for vehicle template selection, game material binding and alpha."""
import tempfile
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from projection import Model, Vehicle, bake
from wt_vehicle_template import prepare_template


def check(root):
    game = root / "game"
    folder = game / "UserSkins/template_sample"
    folder.mkdir(parents=True)
    blk = folder / "sample.blk"
    blk.write_text('name:t="user"\n'
                   'replace_tex{from:t="hull_a*" to:t="custom.tga"}\n'
                   'replace_tex{from:t="hull_n*" to:t="aux.tga"}\n'
                   'replace_tex{from:t="country_camo_green*" to:t="camo.tga"}\n'
                   'set_tex{from:t="turret_c*" to:t="fixed.tga" param:t="camo_skin_tex"}\n',
                   encoding="utf-8")
    for name in ("custom", "aux", "camo", "fixed"):
        Image.new("RGBA", (8, 4), (10, 40, 60, 0)).save(folder / f"{name}.tga")
    obj = root / "sample.obj"
    obj.write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nvt 0 0\nvt 1 0\nvt 0 1\n"
                   "usemtl hull_a__camo\nf 1/1 2/2 3/3\n", encoding="utf-8")
    stage = root / "stage"
    path = prepare_template(game, "sample", "model", None, None, stage, lambda _: None)
    assert path == blk and not stage.exists()
    for category, alpha in (("tanks", 0), ("aircrafts", 64)):
        Image.new("RGBA", (8, 4), (10, 40, 60, alpha)).save(folder / "custom.tga")
        vehicle = Vehicle(dict(model=str(obj), blk=str(path), template=str(folder), category=category))
        model = Model(vehicle)
        assert vehicle.parts == ["custom", "fixed"] and model.part.tolist() == [0]

        def paint(layer, overlays):
            for image in overlays.values():
                image.paste((210, 0, 0, 128), (0, 0, 1, 1))

        out = root / category
        with patch.object(model, "project", side_effect=paint), patch.object(model, "proof", return_value=Image.new("RGB", (1, 1))):
            proof = bake(model, [{"view": "右侧"}], out)
        with Image.open(out / "sample_projection/custom.tga") as baked:
            assert baked.getpixel((0, 0)) == (110, 20, 30, alpha)
        assert proof["custom"].getpixel((0, 0))[3] == (255 if category == "tanks" else alpha)
        with Image.open(out / "sample_projection/fixed.tga") as baked:
            assert baked.getpixel((0, 0)) == (210, 0, 0, 128)
        assert (out / "sample_projection/aux.tga").read_bytes() == (folder / "aux.tga").read_bytes()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as temporary:
        check(Path(temporary))
    print("PASS: installed template selection, model texture aliases, direct/fixed paint, normal copying")
