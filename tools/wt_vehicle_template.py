"""Locate an editable local skin template or generate one from this vehicle's assets."""
import re
import tempfile
from pathlib import Path

from projection import ROOT, read_skin_template


def export_textures(library, ref, vehicle_id, ready, temporary, status):
    from parse.fx_strip import is_fx_material
    from parse.material import DDSx, bakeCamoPairs, getCamoPair
    from util.assetcacher import AssetCacher
    from wtx.skin_blk import clean, write_blk

    written = []
    with library._vehicle_camo(status, fixed_skin=False):
        model = library._open_model(ref, status, geometry=False)
        try:
            library._load_texture_packs(model, status)
            for material in model.materials or ():
                diffuse, camo = getCamoPair(material)
                color = clean(diffuse)
                if (not color or is_fx_material(color) or
                        any(word in str(material.cls) for word in ("weapon_fire", "propeller_", "jet_flame"))):
                    continue
                for name in dict.fromkeys((color, clean(material.normal))):
                    if not name or name in written or not re.fullmatch(r"[a-zA-Z0-9_.-]+", name):
                        continue
                    # An unmapped auxiliary normal can stay in the game, unchanged.
                    if name != color and not re.search(r"(?:^|_)(?:n|nm|normal)(?:_|$)", name.lower()):
                        continue
                    textures = temporary / "textures"
                    material.exportTexture(name, str(temporary), True)
                    source = textures / f"{name}.dds"
                    if not source.exists():
                        status(f"游戏资源中缺少贴图 {name}")
                        continue
                    masked = bool(name == color and camo)
                    if masked:
                        camo_name = clean(camo)
                        if not re.fullmatch(r"[a-zA-Z0-9_.-]+", camo_name):
                            raise ValueError(f"无法读取迷彩贴图名：{camo}")
                        material.exportTexture(camo_name, str(temporary), True)
                        combined = f"{name}__{camo_name}"
                        bakeCamoPairs(str(textures), {combined: (name, camo_name)})
                        source = textures / f"{combined}.dds"
                        if not source.is_file():
                            raise ValueError(f"缺少 {name} 使用的迷彩贴图 {camo_name}")
                    library._dds_to_tga(source, ready / f"{name}.tga", temporary, clear_alpha=masked)
                    written.append(name)
        finally:
            AssetCacher.clearCache(DDSx)
    blk, _ = write_blk(ready, vehicle_id, written)
    return blk


def prepare_template(game, vehicle_id, model_name, library, ref, stage, status) -> Path:
    stage = Path(stage).resolve()
    for name in (vehicle_id, model_name):
        if not name or name in (".", "..") or any(char in name for char in '/\\:*?"<>|'):
            raise ValueError(f"无效的载具资源名称：{name}")
    filename = f"{vehicle_id}.blk"
    output = stage / "template"
    for root in (Path(game) / "UserSkins", ROOT):
        for name in dict.fromkeys((vehicle_id, model_name)):
            blk = root / f"template_{name}" / filename
            if blk.is_file():
                try:
                    read_skin_template(blk, blk.parent)
                except (ValueError, OSError) as error:
                    status(f"模板无法使用：{blk}（{error}）")
                    continue
                status(f"使用已有涂装模板：{blk}")
                return blk.resolve()
    if (output / filename).is_file():
        read_skin_template(output / filename, output)
        return output / filename

    stage.mkdir(parents=True, exist_ok=True)
    status(f"正在从游戏提取 {vehicle_id} 的原尺寸涂装贴图")
    with tempfile.TemporaryDirectory(prefix=".wt-template-", dir=stage) as temp:
        temporary = Path(temp)
        ready = temporary / "ready"
        ready.mkdir()
        blk = export_textures(library, ref, vehicle_id, ready, temporary, status)
        read_skin_template(blk, ready)
        ready.rename(output)
    return output / filename
