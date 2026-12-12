"""The shop can assign several vehicles to one model and a missing model must stay unavailable."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import wt_vehicle_catalog as catalog


def test_catalog():
    with TemporaryDirectory(dir=Path(__file__).resolve().parent) as tmp:
        root = Path(tmp)
        keep = root / "saved"
        (keep / "units").mkdir(parents=True)
        (root / catalog.SHOP).parent.mkdir(parents=True)
        vehicles = ("heli_a", "heli_b", "absent")
        (root / catalog.SHOP).write_text("tree {\n" + "".join(f"\t{vid} {{\n\t}}\n" for vid in vehicles) + "}\n")
        (root / catalog.TAGS).write_text("".join(
            f'{id} {{\n\ttype:t = "helicopter"\n}}\n' for id in ("heli_a", "heli_b", "absent", "dummy")))
        lang = root / "units.csv"
        lang.write_text('"<ID>";"<English>";"<Chinese>"\n"heli_a_0";"Shared";"直\u200b升机"\n'
                        '"heli_b_shop";"Second";""\n', encoding="utf-8")
        folder = root / catalog.DATA / "flightmodels"
        folder.mkdir(parents=True)
        for id in ("heli_a", "heli_b", "absent", "dummy"):
            model = "missing" if id == "absent" else "shared"
            (folder / (id + ".blk")).write_text(f'model:t = "{model}"\n')
        definitions = catalog._definitions(root, lang, keep)
        ref = SimpleNamespace(name="shared", grp="content/base/res/heliaircrafts.grp", kind="DynModel")
        library = SimpleNamespace(cache_dir=root, all_models=lambda: [ref], _grp_rank=lambda r, key: 0)
        with patch.object(catalog, "_vehicle_data", return_value=(keep, definitions)):
            rows = catalog.catalog_rows(root, library, print)
        assert [(r["id"], r["name"], r["type"], r["model"]) for r in rows] == [
            ("heli_a", "直升机", "直升机", "shared"), ("heli_b", "Second", "直升机", "shared")]
        assert [r["name_en"] for r in rows] == ["Shared", "Second"]
        assert all(r["grp"] == ref.grp and Path(r["unit_blk"]).is_file() for r in rows)
        assert (folder / "heli_a.blk").exists()


if __name__ == "__main__":
    test_catalog()
    print("vehicle catalog OK")
