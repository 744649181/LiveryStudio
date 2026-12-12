"""Import, edit, reopen and install a community skin without touching the game."""
import hashlib
import tempfile
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from PIL import Image

from projection import ROOT, Model, Vehicle, read_project, write_plan
from studio_game_actions import install_current, install_skin, prepare_community_skin
from studio_viewport import Viewport


def test_actions(root):
    sample = ROOT / "community/livery-studio/examples"
    vehicle = Vehicle(dict(model=str(sample / "two-panels.obj"), template=str(sample),
                           blk=str(sample / "two-panels.blk"), name="Two panels"))
    archive = root / "player-skin.zip"
    base = (19, 85, 107, 255)
    Image.new("RGBA", (256, 128), base).save(root / "paint.dds")
    with zipfile.ZipFile(archive, "w") as out:
        out.writestr("Player/skin.blk", 'replace_tex { from:t="sheet*" to:t="Maps/PAINT.dds" }')
        out.write(root / "paint.dds", "Player/Maps/paint.dds")
        out.writestr("Player/unused.exe", b"never extract")
    digest = hashlib.sha256(archive.read_bytes()).digest()
    cache = root / "community"
    skin = prepare_community_skin(vehicle, archive, cache)
    assert skin.parts == ["sheet"] and skin.size("sheet") == (256, 128)
    assert not list(cache.rglob("*.exe"))
    with Image.open(skin.template / "sheet.tga") as tex:
        assert tex.getpixel((10, 10)) == base
    layers = [dict(asset=str(sample / "stripe.png"), x=800, y=480, width=510,
                   scope="网格/panel_a", angle=0, view="右侧")]
    plan = root / "edited.json"
    write_plan(plan, layers, skin)
    saved = read_project(plan)
    model = Model(Vehicle(saved["vehicle"]))
    view = Viewport(model)
    camera = model.fitted("右侧")
    before = np.asarray(view.render(camera, "", [], (440, 260)))
    after = np.asarray(view.render(camera, "", layers, (440, 260)))
    assert np.all(before == base[:3], axis=2).sum() > 5000
    assert np.any(before != after, axis=2).sum() > 50
    assert np.array_equal(before[:, 223:], after[:, 223:])
    game = root / "game"
    (game / "content").mkdir(parents=True)
    (game / "aces.vromfs.bin").write_bytes(b"untouched")
    first = install_skin(model, [], game)
    installed = install_skin(model, saved["layers"], game)
    assert installed != first and first.parent == installed.parent == game / "UserSkins"
    assert {p.name for p in installed.iterdir()} == {"two-panels.blk", "sheet.tga"}
    with Image.open(first / "sheet.tga") as a, Image.open(installed / "sheet.tga") as b:
        assert np.any(np.asarray(a)[:, :128] != np.asarray(b)[:, :128])
        assert np.array_equal(np.asarray(a)[:, 128:], np.asarray(b)[:, 128:])
    assert (game / "aces.vromfs.bin").read_bytes() == b"untouched"
    assert hashlib.sha256(archive.read_bytes()).digest() == digest
    names = set(first.parent.iterdir())
    with patch("studio_game_actions.bake_skin", side_effect=OSError("disk full")):
        try:
            install_skin(model, layers, game)
        except OSError:
            pass
        else:
            raise AssertionError("failed bake was published")
    assert names == set(first.parent.iterdir())
    for save in (False, True):
        settings = SimpleNamespace(settings_saved=False)
        window = SimpleNamespace(wait_window=lambda dialog: setattr(dialog, "settings_saved", save))
        studio = SimpleNamespace(window=window, busy=False, model=model, layers=[])
        with (patch("studio_preferences.get_game_path", side_effect=[None, game]),
              patch("studio_preferences.open_settings", return_value=settings),
              patch("studio_game_actions.run_job") as run):
            install_current(studio)
            assert run.call_count == int(save)
    bad = root / "bad.zip"
    for blk in ('replace_tex { from:t="sheet*" to:t="../outside.tga" }',
                'replace_tex { from:t="different_vehicle*" to:t="paint.dds" }',
                'include "elsewhere.blk"\nreplace_tex { from:t="sheet*" to:t="paint.dds" }'):
        with zipfile.ZipFile(bad, "w") as out:
            out.writestr("skin.blk", blk)
            out.write(root / "paint.dds", "paint.dds")
        try:
            prepare_community_skin(vehicle, bad, cache)
        except ValueError:
            pass
        else:
            raise AssertionError("unsafe or mismatched skin imported")
    assert len(list(cache.iterdir())) == 1
    print("Verified community DDS import, large 3D skin preview, scoped decal, project reopen, "
          "two isolated installs, failure rollback and rejected invalid skins.")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temporary:
        test_actions(Path(temporary))
