"""Exercise selecting a shared model, preparing its own template and reopening the result."""
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from PIL import Image

from extract_white_model import matching_rows, prepare_vehicle
from projection import Model, Vehicle


def check():
    rows = [dict(id=name, model="shared_body", name=name, type="固定翼飞机") for name in ("j11", "j_11")]
    assert matching_rows(rows, "J_11", exact=True) == [rows[1]]
    assert matching_rows(rows, "j-11", exact=True) == rows
    assert matching_rows(rows, "shared_body", exact=True) == rows

    with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as temp:
        root = Path(temp)
        game = root / "game"
        pack = game / "content/base/res/aircrafts/shared.grp"
        pack.parent.mkdir(parents=True)
        pack.touch()
        template = game / "UserSkins/template_j_11"
        template.mkdir(parents=True)
        (template / "j_11.blk").write_text(
            'replace_tex { from:t="shared_body_c*" to:t="blue_variant.tga" }', encoding="utf-8")
        Image.new("RGBA", (4, 4)).save(template / "blue_variant.tga")
        obj = root / "source.obj"
        obj.write_text("g hull\nv 0 0 0\nv 1 0 0\nv 0 1 0\nvt 0 0\nvt 1 0\nvt 0 1\n"
                       "usemtl shared_body_c\nf 1/1 2/2 3/3\n", encoding="utf-8")
        library = SimpleNamespace(cache_dir=root / "cache", export_obj=Mock(return_value=obj))
        ref = SimpleNamespace(name="shared_body", grp=pack.relative_to(game).as_posix())
        config = prepare_vehicle(game, library, rows[1], ref)
        model = Model(Vehicle(config))
        assert model.vehicle.parts == ["blue_variant"] and model.part.tolist() == [0]
        assert model.vehicle.blk.name == "j_11.blk" and model.vehicle.blk.is_relative_to(config.parent)
        assert prepare_vehicle(game, library, rows[1], ref) == config
        library.export_obj.assert_called_once()
        print("OK - selected vehicle, shared model, editable template and cache reuse")


if __name__ == "__main__":
    check()
