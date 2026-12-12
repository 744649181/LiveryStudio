"""Resolve the installed game's shop vehicles to exterior models and skinning definitions."""
import csv
import json
import os
import re
import shutil
import tempfile
from pathlib import Path


TYPES = {
    "aircraft": ("固定翼飞机", "flightmodels"),
    "helicopter": ("直升机", "flightmodels"),
    "tank": ("地面载具", "units/tankmodels"),
    "ship": ("舰艇", "units/ships"),
}
SHOP = Path("char.vromfs.bin_u/config/shop.blk")
TAGS = Path("char.vromfs.bin_u/config/unittags.blk")
DATA = Path("aces.vromfs.bin_u/gamedata")
LANG = Path("lang.vromfs.bin_u/lang/units.csv")
MODEL = re.compile(rb'^model\s*:\s*t\s*=\s*"([^"]+)"', re.M)


def _display_names(path):
    if not path.is_file():
        return {}
    names = {}
    with path.open(encoding="utf-8-sig", newline="") as src:
        for row in csv.DictReader(src, delimiter=";"):
            key = next(iter(row.values())) or ""
            if key.endswith(("_0", "_shop")):
                en = (row.get("<English>") or "").replace("\u200b", "").strip()
                name = (row.get("<Chinese>") or en).replace("\u200b", "").strip()
                if name:
                    names[key.casefold()] = (name, en)
    return names


def _definitions(source, lang, keep, move=False):
    shop = set(re.findall(r'^\s*([\w.-]+)\s*\{', (source / SHOP).read_text(encoding="utf-8"), re.M))
    tags = re.split(r'^([\w.-]+)\s*\{[^\S\n]*$', (source / TAGS).read_text(encoding="utf-8"), flags=re.M)
    names = _display_names(lang)
    result = []
    for vid, block in zip(tags[1::2], tags[2::2]):
        if vid not in shop:
            continue
        unit_type = re.search(r'^\ttype\s*:\s*t\s*=\s*"([^"]+)"', block, re.M)
        if not unit_type or unit_type[1] not in TYPES:
            continue
        label, folder = TYPES[unit_type[1]]
        unit = source / DATA / folder / (vid + ".blk")
        if not unit.is_file():
            continue
        with unit.open("rb") as src:
            start = src.read(4096)
            match = MODEL.search(start) or MODEL.search(start + src.read())
        if not match:
            continue
        saved = keep / "units" / unit.name
        if move:
            unit.replace(saved)
        else:
            shutil.copyfile(unit, saved)
        name, en = names.get(vid + "_0") or names.get(vid + "_shop") or (vid, vid)
        result.append(dict(id=vid, name=name, name_en=en or vid, type=label, model=match[1].decode("utf-8"),
                           unit_blk=str(saved.relative_to(keep))))
    return result


def _vehicle_data(game, cache, status):
    from vehicle_core.VehicleLook import run_wt_ext
    from wtx import ROOT as explorer
    from wtx.vehicles import VehicleCatalog, find_wt_ext

    decoder = find_wt_ext(explorer)
    signature = VehicleCatalog(game, decoder or explorer / "wt_ext_cli.exe", cache)._signature()
    cache.mkdir(parents=True, exist_ok=True)
    private = cache / ("vehicles_v2_" + signature)
    saved = private / "vehicles.json"
    if not saved.is_file():
        # Asset Explorer's own complete, version-matched unpack can supply the files read-only.
        external_roots = [Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local"),
                          Path.home() / "AppData/Local"]
        candidates = [root / "WT Asset Explorer" / ("gamedata_" + signature) for root in external_roots]
        existing = next((p for p in candidates if (p / ".complete").is_file()
                         and (p / TAGS).is_file() and (p / SHOP).is_file() and (p / DATA).is_dir()), None)
        with tempfile.TemporaryDirectory(prefix=".catalog-", dir=cache) as tmp:
            stage = Path(tmp)
            keep = stage / "ready"
            (keep / "units").mkdir(parents=True)
            if existing:
                status("正在读取已解包的载具清单")
                language = existing / "lang" / LANG
                if not language.is_file():
                    language = existing / "lang/units.csv"
                definitions = _definitions(existing, language, keep)
            else:
                if not decoder:
                    raise FileNotFoundError("找不到 WT Asset Explorer 的 wt_ext_cli.exe，无法读取载具清单。")
                unpacked = stage / "unpacked"
                targets = (("char", "config/shop.blk"), ("char", "config/unittags.blk"),
                           ("aces", "gamedata/flightmodels"), ("aces", "gamedata/units/tankmodels"),
                           ("aces", "gamedata/units/ships"))
                for archive, subpath in targets:
                    status(f"正在读取 {subpath}")
                    if not run_wt_ext(decoder, game / f"{archive}.vromfs.bin", unpacked, subpath, "BlkText"):
                        raise RuntimeError(f"无法读取 {archive}.vromfs.bin 中的 {subpath}。")
                language = game / "lang/units.csv"
                if not language.is_file():
                    run_wt_ext(decoder, game / "lang.vromfs.bin", unpacked, "lang/units.csv", "Raw")
                    language = unpacked / LANG
                definitions = _definitions(unpacked, language, keep, move=True)
            if not definitions:
                raise ValueError("已读取游戏配置，未找到带外观模型定义的载具。")
            (keep / saved.name).write_text(json.dumps(definitions, ensure_ascii=False), encoding="utf-8")
            try:
                keep.rename(private)
            except OSError:
                if not saved.is_file():
                    raise
    return private, json.loads(saved.read_text(encoding="utf-8"))


def catalog_rows(game, library, status):
    """Return shop vehicles that have an exact, installed exterior DynModel."""
    private, definitions = _vehicle_data(game, library.cache_dir, status)
    models = {}
    for ref in library.all_models():
        if ref.kind == "DynModel":
            models.setdefault(ref.name.casefold(), []).append(ref)
    rows = []
    for row in definitions:
        key = row["model"].casefold()
        refs = models.get(key) or models.get(key + "_dynmodel")
        if refs:
            ref = min(refs, key=lambda item: library._grp_rank(item, key))
            rows.append(dict(row, model=ref.name, grp=ref.grp, unit_blk=str((private / row["unit_blk"]).absolute())))
    return rows
