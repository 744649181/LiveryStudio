"""Hot-reload in-place game installer, WT Live ZIP packager, multi-view proof & offline WebGL2 showcase builder."""
from __future__ import annotations

import base64
import gzip
from html import escape
import io
import json
import os
from pathlib import Path
import shutil
import tempfile
from typing import Any
import uuid
import zipfile

import numpy as np
from PIL import Image

from extract_white_model import is_game
from gpu_baker import GPUBaker
from project_v3 import flatten_render_stack, sanitize_filename, save_project_v3, validate_v3
from projection import ROOT, Model
from studio_game_actions import texture_rules


def install_skin_hot_reload(
    model: Model,
    project: dict[str, Any],
    game_dir: str | Path,
    *,
    bundle_dir: Path | None = None,
    install_name: str | None = None,
    baker: GPUBaker | None = None,
) -> dict[str, Any]:
    """Bake and atomically replace a stable folder under War Thunder/UserSkins/<install_name> for 1-click refresh."""
    game = Path(game_dir).resolve()
    if not is_game(game):
        raise ValueError("请先选择有效的《战争雷霆》游戏根目录（需包含 aces.vromfs.bin 与 content）")
    home = (game / "UserSkins").resolve()
    if home.parent != game:
        raise ValueError("UserSkins 路径异常，拒绝写入")
    home.mkdir(exist_ok=True)

    normalized = validate_v3(project)
    folder_name = sanitize_filename(install_name or normalized.get("install_name") or f"LiveryStudio_{model.vehicle.blk.stem}",
                                    f"LiveryStudio_{model.vehicle.blk.stem}")
    target = (home / folder_name).resolve()
    if target.parent != home or target != home / folder_name or (target.exists() and not target.is_dir()):
        raise ValueError(f"非法的涂装安装目录名：{folder_name}")

    # Validate template blk rules before touching disk
    texture_rules(model.vehicle.blk.read_text(encoding="utf-8-sig"))

    gpu = baker or GPUBaker(model)
    stage_parent = Path(tempfile.mkdtemp(prefix=".staging-", dir=home))
    staged = stage_parent / "skin"
    backup: Path | None = None
    try:
        gpu.bake_v3(normalized, staged, bundle_dir=bundle_dir)
        # Validate baked blk and every referenced file
        baked_blk = staged / model.vehicle.blk.name
        rules = texture_rules(baked_blk.read_text(encoding="utf-8-sig"))
        for _, fields in rules:
            tex_file = staged / fields["to"]
            if not tex_file.is_file():
                raise FileNotFoundError(f"烘焙结果缺少贴图文件：{fields['to']}")

        overwritten = target.exists()
        if overwritten:
            backup = home / f".backup-{uuid.uuid4().hex[:10]}"
            os.replace(target, backup)
        try:
            os.replace(staged, target)
        except Exception:
            if backup is not None and backup.exists() and not target.exists():
                os.replace(backup, target)
            raise
        else:
            if backup is not None and backup.exists():
                shutil.rmtree(backup, ignore_errors=True)
    finally:
        shutil.rmtree(stage_parent, ignore_errors=True)

    return {
        "installed_dir": str(target),
        "folder_name": folder_name,
        "overwritten": overwritten,
        "bake_resolution": normalized.get("bake_resolution", "native"),
        "files": sorted(p.name for p in target.iterdir() if p.is_file()),
    }


def export_skin_package(
    model: Model,
    project: dict[str, Any],
    destination: str | Path,
    *,
    bundle_dir: Path | None = None,
    zip_only: bool = False,
    include_proofs: bool = True,
    include_showcase: bool = False,
    baker: GPUBaker | None = None,
) -> dict[str, Any]:
    """Export either a clean WT Live single-folder .zip or a complete deliverables directory (skin + proofs + bundle + HTML)."""
    normalized = validate_v3(project)
    gpu = baker or GPUBaker(model)
    dest = Path(destination).resolve()
    skin_folder_name = sanitize_filename(
        normalized.get("install_name") or f"{model.vehicle.blk.stem}_{normalized['name']}",
        f"{model.vehicle.blk.stem}_skin",
    )

    if zip_only or dest.suffix.lower() == ".zip":
        dest.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".zipstage-") as tmp_root:
            skin_stage = Path(tmp_root) / skin_folder_name
            gpu.bake_v3(normalized, skin_stage, bundle_dir=bundle_dir)
            tmp_zip = Path(tmp_root) / "package.zip"
            with zipfile.ZipFile(tmp_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                for item in sorted(skin_stage.iterdir()):
                    if item.is_file():
                        zf.write(item, f"{skin_folder_name}/{item.name}")
            os.replace(tmp_zip, dest)
        return {
            "zip_path": str(dest),
            "skin_folder_name": skin_folder_name,
            "bake_resolution": normalized.get("bake_resolution", "native"),
        }

    if dest.exists():
        raise FileExistsError(f"导出目录已存在，请指定新目录：{dest}")
    dest.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".export-") as stage_root:
        out = Path(stage_root) / "result"
        out.mkdir()
        skin_dir = out / skin_folder_name
        overlays = gpu.bake_v3(normalized, skin_dir, bundle_dir=bundle_dir, preview_folder=out)
        save_project_v3(normalized, out / f"{sanitize_filename(normalized['name'], 'project')}.livery",
                        source_bundle=bundle_dir)

        # Pack ready-to-share game skin ZIP inside export directory
        zip_path = out / f"{skin_folder_name}_游戏涂装.zip"
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for item in sorted(skin_dir.iterdir()):
                if item.is_file():
                    zf.write(item, f"{skin_folder_name}/{item.name}")

        proof_paths: list[str] = []
        if include_proofs:
            flat_layers = flatten_render_stack(normalized)
            cameras: list[tuple[str, Any]] = [("右前斜视", "右前斜视"), ("右侧", "右侧")]
            if any(n.get("mirror") for n in flat_layers):
                cameras.append(("左侧", "左侧"))
            for bm in normalized.get("bookmarks", []):
                cameras.append((f"书签_{sanitize_filename(bm['name'], 'view')}", tuple(bm["camera"])))
            seen = set()
            for label, cam in cameras:
                if label in seen:
                    continue
                seen.add(label)
                proof_name = f"回贴_{label}.png"
                model.proof(cam, overlays).save(out / proof_name)
                proof_paths.append(proof_name)

        showcase_name: str | None = None
        if include_showcase:
            showcase_file = _build_webgl2_showcase(model, normalized, overlays, out)
            if showcase_file is not None:
                showcase_name = showcase_file.name

        os.replace(out, dest)

    return {
        "directory": str(dest),
        "skin_dir": str(dest / skin_folder_name),
        "zip_path": str(dest / zip_path.name),
        "previews": [str(dest / name) for name in proof_paths],
        "showcase_html": str(dest / showcase_name) if showcase_name else None,
    }


def _image_data_uri(img: Image.Image, fmt: str = "PNG", **kwargs: Any) -> str:
    buf = io.BytesIO()
    img.save(buf, format=fmt, **kwargs)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/{fmt.lower()};base64,{b64}"


def _build_webgl2_showcase(model: Model, project: dict[str, Any],
                           overlays: dict[str, Image.Image], out_dir: Path) -> Path | None:
    """Generate a standalone interactive WebGL2 HTML showcase using the repo's 展厅模板.html if present."""
    template_path = ROOT / "assets/青玉行云/展厅模板.html"
    if not template_path.is_file():
        return None
    from studio_viewport import Viewport

    vehicle = model.vehicle
    cutouts = [vehicle.tiled_cutout_slot] if vehicle.tiled_cutout_slot >= 0 else []
    slots = model.part.copy()
    neutral = len(vehicle.parts)
    slots[slots < 0] = neutral
    tracks = np.isin(model.group, [idx for idx, name in enumerate(model.meshes) if name.startswith("track_")])
    slots[(model.part < 0) & tracks] = neutral + 1
    order = np.argsort(slots, kind="stable")
    stream = np.concatenate((model.xyz[order], model.uv[order]), axis=2).reshape(-1, 5)
    vertices, indices = np.unique(stream, axis=0, return_inverse=True)
    binary = vertices.astype("<f4").tobytes() + indices.ravel().astype("<u4").tobytes()

    viewer = Viewport(model)
    viewer.set_proofs(overlays)

    presets = []
    view_specs: list[tuple[str, str, Any]] = [
        ("整车", f"{project['name']} · 右前总览", model.fitted("右前斜视")),
        ("右侧", "右侧正视", model.fitted("右侧")),
        ("左侧", "左侧正视", model.fitted("左侧")),
        ("车顶", "顶部俯视", model.fitted("车顶")),
        ("车尾", "尾部视角", model.fitted("车尾")),
    ]
    for bm in project.get("bookmarks", []):
        view_specs.append((bm["name"][:6], bm["name"], tuple(bm["camera"])))

    for title, caption, cam in view_specs:
        yaw, pitch, cx, cy, cz, scale = cam
        width_units = 1600.0 / max(scale, 1e-4)
        height_units = 960.0 / max(scale, 1e-4)
        proof = viewer.render(cam, "", [], (1280, 768), proof=True)
        presets.append({
            "title": title,
            "caption": caption,
            "yaw": float(yaw),
            "pitch": float(pitch),
            "center": [float(cx), float(cy), float(cz)],
            "width": float(width_units),
            "height": float(height_units),
            "still": _image_data_uri(proof, "WEBP", quality=90),
        })

    data = {
        "mesh": base64.b64encode(gzip.compress(binary, compresslevel=6, mtime=0)).decode("ascii"),
        "vertices": int(len(vertices)),
        "counts": (np.bincount(slots, minlength=neutral + 2) * 3).tolist(),
        "photos": presets,
        "cutouts": cutouts,
        "maps": [
            _image_data_uri(overlays[part].convert("RGBA" if slot in cutouts else "RGB"), "PNG")
            for slot, part in enumerate(vehicle.parts)
        ],
    }
    html = template_path.read_text(encoding="utf-8")
    chips = '<i class="chip" style="background:#a4dfcf"></i>智能涂装工作台 1.0'
    seal = escape((project["name"] or "涂")[:1])
    html = (
        html.replace("__LIVERY_NAME__", escape(project["name"]))
        .replace("__SEAL__", seal)
        .replace("__PALETTE__", chips)
        .replace("__THEME__", "jade")
        .replace("__FONT_FACE__", "")
        .replace("__FONT_CREDIT__", "")
        .replace("__BAKED_DATA__", json.dumps(data, ensure_ascii=False, separators=(",", ":")))
    )
    out_file = out_dir / f"{sanitize_filename(project['name'], 'showcase')}.html"
    out_file.write_text(html, encoding="utf-8")
    return out_file
