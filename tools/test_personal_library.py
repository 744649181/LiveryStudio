"""Personal library and batch regressions. Use disposable images and isolated preferences."""
import json
import os
import tempfile
from pathlib import Path
from threading import Lock
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image

import engine_server
from studio_preferences import save_settings
from test_engine_server_e2e import _dispatch


def run(root):
    state = SimpleNamespace(project={"assets": {}}, bundle_dir=None, lock=Lock(), version=0, revision=lambda: "rev")
    handler = engine_server.make_handler(state, None)

    def request(route, payload=None, status=200, **options):
        code, _, data = _dispatch(handler, "GET" if payload is None else "POST", "/api/" + route, payload, **options)
        assert code == status, (route, code, data[:300])
        return json.loads(data)

    save_settings(language="zh", personal_assets_dir=root / "library")
    original = root / "library" / "孤本.png"
    Image.new("RGB", (2, 3), "red").save(original)
    raw = original.read_bytes()
    item = {"rel_path": original.name, "path": str(original)}
    assert request("personal_assets")["items"][0]["path"] == str(original)
    assert not request("personal_assets/delete", {"rel_path": original.name})["items"]
    assert original.read_bytes() == raw and not request("personal_assets")["items"]
    save_settings(personal_assets_dir=root / "other")
    (root / "other" / original.name).write_bytes(raw)
    assert len(request("personal_assets")["items"]) == 1
    request("personal_assets/restore", item, 400)
    save_settings(personal_assets_dir=original.parent)
    assert request("personal_assets?removed=1")["items"][0]["filename"] == original.name
    assert request("personal_assets/restore", item)["items"][0]["filename"] == original.name
    assert not request("personal_assets?removed=1")["items"]
    print("PASS hide, rescan, per-library isolation, restore, original bytes preserved")

    confirmed = {**item, "confirm": True}
    route = "personal_assets/recycle"
    with patch.object(engine_server, "recycle_file", side_effect=OSError("unavailable")) as recycle:
        request(route, item, 400)
        request(route, {"rel_path": original.name, "confirm": True}, 400)
        request(route, {**confirmed, "path": str(root / "other" / original.name)}, 400)
        request(route, {**confirmed, "rel_path": "../other/" + original.name}, 400)
        request(route, confirmed, 403, origin="https://other.invalid")
        recycle.assert_not_called()
        request(route, confirmed, 400)
        recycle.assert_called_once_with(original)
        request("asset/import_many", {"paths": [str(original)]})
        request(route, confirmed, 400)
        recycle.assert_called_once_with(original)
        assert original.read_bytes() == raw
    with patch.object(engine_server, "_reveal_file") as launch:
        request("personal_assets/reveal", item, 200 if os.name == "nt" else 400)
        if os.name == "nt":
            launch.assert_called_once_with(original)
    print("PASS confirmation, exact path, unsupported recycle, active reference, reveal target")

    folder = root / "batch"
    (folder / "nested").mkdir(parents=True)
    (folder / "other.txt").write_text("skip")
    for i in range(201):
        dest = folder if i % 2 else folder / "nested"
        Image.new("RGB", (2, 2), (i, 0, 0)).save(dest / f"{i}.png")
        if i >= 198:
            res = request("asset/import_folder", {"folder": str(folder)})
            assert res["count"] == res["total"] == i + 1 and not res["remaining"] and not res["failures"]
    assert len(state.project["assets"]) == 202
    (folder / "broken.png").write_bytes(b"invalid")
    options = {"folder": str(folder), "batch_size": 100}
    first = request("asset/import_folder", options)
    second = request("asset/import_many", {**options, "paths": first["remaining"]})
    third = request("asset/import_many", {**options, "paths": second["remaining"]})
    batches = (first, second, third)
    assert [len(b["remaining"]) for b in batches] == [102, 2, 0]
    assert sum(b["count"] for b in batches) == 201
    assert len({a["id"] for b in batches for a in b["assets"]}) == 201
    assert [Path(f["path"]).name for b in batches for f in b["failures"]] == ["broken.png"]
    print("PASS 199/200/201 recursive imports, 100+100+2 batches, invalid file reported")

    copies = {"paths": [str(folder / "nested" / "0.png")], "save_to_personal": True, "category": "a/b"}
    request("asset/import_many", copies)
    request("asset/import_many", copies)
    assert sorted(p.name for p in (original.parent / "a" / "b").glob("*.png")) == ["0.png", "0_1.png"]
    with patch.object(engine_server, "_copy_to_personal_library", side_effect=OSError("read-only")):
        failed = request("asset/import_many", copies)
        assert failed["count"] == 1 and "收藏失败" in failed["failures"][0]["reason"]
    assert original.read_bytes() == raw
    print("PASS nested categories, existing files not overwritten, partial failure distinguished")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"WT_LIVERY_STUDIO_SETTINGS": str(Path(tmp) / "settings.json")}):
        run(Path(tmp).resolve())
