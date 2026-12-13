"""Self-contained vehicle-studio-3 project bundles, asset store, relinking, and v1/v2 migration."""
from __future__ import annotations

import copy
import hashlib
import io
import json
import math
import os
import re
import shutil
import tempfile
import uuid
import zipfile
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from dds_texture import open_texture
from projection import CANVAS, ROOT, VIEWS, Vehicle, block_union, layer_camera, read_project, reference

FORMAT_V3 = "vehicle-studio-3"
BLEND_MODES = ("normal", "multiply", "screen", "overlay", "soft_light")
NODE_KINDS = ("folder", "decal", "tile", "fill_recolor", "text", "shape")
PROJECTED_KINDS = ("decal", "tile", "text", "shape")
RECOLOR_MODES = ("solid", "eyedropper", "hsl")
BAKE_RESOLUTIONS = ("native", "4k")
TEXTURE_FORMATS = ("tga", "dds", "dds_dxt5")

MATERIAL_PRESETS: dict[str, tuple[float, float] | None] = {
    "inherit": None,
    "matte": (0.14, 0.00),
    "semi_gloss": (0.42, 0.00),
    "gloss": (0.86, 0.04),
    "metal": (0.76, 0.92),
    "pearl": (0.80, 0.36),
}


def new_id(prefix: str = "node") -> str:
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


def sanitize_filename(name: str, fallback: str = "item") -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", str(name).strip()).strip(" .")
    return (cleaned[:80] or fallback)


def parse_hex_color(value: str, *, allow_alpha: bool = True) -> tuple[int, int, int, int]:
    if not isinstance(value, str):
        raise ValueError(f"颜色值须为十六进制字符串：{value!r}")
    raw = value.strip()
    if raw.startswith("#"):
        raw = raw[1:]
    if len(raw) == 3 and all(c in "0123456789abcdefABCDEF" for c in raw):
        raw = "".join(c * 2 for c in raw) + "ff"
    elif len(raw) == 6 and all(c in "0123456789abcdefABCDEF" for c in raw):
        raw = raw + "ff"
    elif allow_alpha and len(raw) == 8 and all(c in "0123456789abcdefABCDEF" for c in raw):
        pass
    else:
        raise ValueError(f"无效的十六进制颜色：{value}")
    r, g, b, a = (int(raw[i:i + 2], 16) for i in (0, 2, 4, 6))
    return (r, g, b, a if allow_alpha else 255)


def normalize_hex_color(value: str, *, allow_alpha: bool = True) -> str:
    r, g, b, a = parse_hex_color(value, allow_alpha=allow_alpha)
    if not allow_alpha or a == 255:
        return f"#{r:02X}{g:02X}{b:02X}"
    return f"#{r:02X}{g:02X}{b:02X}{a:02X}"


def default_material() -> dict[str, Any]:
    return {"mode": "inherit", "smoothness": 0.42, "metalness": 0.0}


def normalize_material(spec: dict[str, Any] | None) -> dict[str, Any]:
    if not spec:
        return default_material()
    if not isinstance(spec, dict):
        raise ValueError("material 须为对象")
    mode = spec.get("mode", "inherit")
    if mode not in MATERIAL_PRESETS:
        raise ValueError(f"不支持的材质模式：{mode}")
    preset = MATERIAL_PRESETS[mode] or (0.42, 0.0)
    smoothness = float(spec.get("smoothness", preset[0]))
    metalness = float(spec.get("metalness", preset[1]))
    if not (0.0 <= smoothness <= 1.0 and 0.0 <= metalness <= 1.0):
        raise ValueError("smoothness 与 metalness 须在 0.0–1.0 之间")
    return {"mode": mode, "smoothness": round(smoothness, 4), "metalness": round(metalness, 4)}


def normalize_box4(values: Any, *, low: float = 0.0, high: float = 0.5, field: str = "box") -> list[float]:
    if values is None:
        return [0.0, 0.0, 0.0, 0.0]
    if isinstance(values, (int, float)):
        v = float(values)
        values = [v, v, v, v]
    if not isinstance(values, (list, tuple)) or len(values) != 4:
        raise ValueError(f"{field} 须为单数值或 [上, 右, 下, 左] 四元数组")
    out = [round(float(v), 4) for v in values]
    if not all(math.isfinite(v) and low <= v <= high for v in out):
        raise ValueError(f"{field} 数值超出范围 [{low}, {high}]")
    if field == "crop" and (out[0] + out[2] >= 0.95 or out[1] + out[3] >= 0.95):
        raise ValueError("裁切上下或左右之和不能超过 0.95")
    return out


def normalize_falloff(values: Any) -> list[float]:
    if values is None:
        return [70.0, 88.0]
    if not isinstance(values, (list, tuple)) or len(values) != 2:
        raise ValueError("normal_falloff 须为 [起始角°, 截止角°]")
    start, end = float(values[0]), float(values[1])
    if not (0.0 <= start <= 90.0 and 0.0 < end <= 90.0 and start <= end):
        raise ValueError("normal_falloff 角度须在 0°–90° 且起始角不大于截止角")
    return [round(start, 2), round(end, 2)]


def normalize_scope(scope: Any, groups: dict[str, tuple[str, ...]] | None = None) -> str | list[str]:
    if scope is None or scope == "" or scope == "整车":
        return ""
    if isinstance(scope, (list, tuple)):
        return list(block_union(scope))
    if isinstance(scope, str):
        if scope.startswith("组合/"):
            name = scope[3:]
            if groups is not None and name not in groups:
                raise ValueError(f"找不到命名分区：{name}")
            return scope
        if scope.startswith(("材质/", "网格/", "面板/", "UV岛/")):
            return scope
    raise ValueError(f"无效的作用域 scope：{scope!r}")


def normalize_color_spec(spec: dict[str, Any] | None) -> dict[str, Any]:
    spec = dict(spec or {})
    mode = spec.get("mode", "solid")
    if mode not in RECOLOR_MODES:
        raise ValueError(f"不支持的调色模式：{mode}")
    out: dict[str, Any] = {
        "mode": mode,
        "target_color": normalize_hex_color(spec.get("target_color", "#4BBDFF"), allow_alpha=False),
        "strength": round(float(spec.get("strength", 1.0)), 4),
        "preserve_shading": bool(spec.get("preserve_shading", True)),
        "sample_color": normalize_hex_color(spec.get("sample_color", "#FFFFFF"), allow_alpha=False),
        "tolerance": round(float(spec.get("tolerance", 12.0)), 2),
        "hue_shift": round(float(spec.get("hue_shift", 0.0)), 2),
        "saturation": round(float(spec.get("saturation", 0.0)), 4),
        "lightness": round(float(spec.get("lightness", 0.0)), 4),
    }
    if not 0.0 <= out["strength"] <= 1.0:
        raise ValueError("调色强度 strength 须在 0.0–1.0 之间")
    if not 0.0 <= out["tolerance"] <= 100.0:
        raise ValueError("吸管容差 tolerance 须在 0–100 之间")
    if not -180.0 <= out["hue_shift"] <= 180.0:
        raise ValueError("hue_shift 须在 -180 到 180 之间")
    if not (-1.0 <= out["saturation"] <= 1.0 and -1.0 <= out["lightness"] <= 1.0):
        raise ValueError("saturation 与 lightness 须在 -1.0 到 1.0 之间")
    return out


def normalize_text_spec(spec: dict[str, Any] | None) -> dict[str, Any]:
    spec = dict(spec or {})
    text = str(spec.get("text", "01"))
    if not text.strip():
        raise ValueError("文字层内容不能为空")
    size = int(spec.get("size", 160))
    if not 12 <= size <= 640:
        raise ValueError("字号 size 须在 12–640 之间")
    stroke_width = int(spec.get("stroke_width", 0))
    if not 0 <= stroke_width <= 60:
        raise ValueError("描边宽度须在 0–60 之间")
    padding = spec.get("padding", [28, 18])
    if not isinstance(padding, (list, tuple)) or len(padding) != 2:
        raise ValueError("padding 须为 [水平内边距, 垂直内边距]")
    plate_grad = spec.get("plate_gradient")
    return {
        "text": text,
        "vertical": bool(spec.get("vertical", False)),
        "font": str(spec.get("font", "msyh")),
        "size": size,
        "letter_spacing": int(spec.get("letter_spacing", 0)),
        "line_spacing": int(spec.get("line_spacing", 12)),
        "fill": normalize_hex_color(spec.get("fill", "#F0DFA8")),
        "stroke": normalize_hex_color(spec.get("stroke", "#0E1410")),
        "stroke_width": stroke_width,
        "plate": bool(spec.get("plate", False)),
        "plate_fill": normalize_hex_color(spec.get("plate_fill", "#0E1410D8")),
        "plate_gradient": normalize_hex_color(plate_grad) if plate_grad else None,
        "plate_border": normalize_hex_color(spec.get("plate_border", "#C9A227")),
        "plate_border_width": int(spec.get("plate_border_width", 4)),
        "plate_radius": int(spec.get("plate_radius", 14)),
        "padding": [max(0, int(padding[0])), max(0, int(padding[1]))],
    }


def normalize_shape_spec(spec: dict[str, Any] | None) -> dict[str, Any]:
    spec = dict(spec or {})
    shape = spec.get("shape", "stripe")
    if shape not in ("stripe", "hazard", "double_line", "frame", "circle", "chevron", "star", "roundel"):
        raise ValueError(f"不支持的几何形状类型：{shape}")
    canvas_size = spec.get("canvas_size", [800, 140])
    if not isinstance(canvas_size, (list, tuple)) or len(canvas_size) != 2:
        raise ValueError("canvas_size 须为 [宽, 高]")
    cw, ch = int(canvas_size[0]), int(canvas_size[1])
    if not (8 <= cw <= 4096 and 8 <= ch <= 4096):
        raise ValueError("形状画布宽高须在 8–4096 之间")
    fill_end = spec.get("fill_end")
    return {
        "shape": shape,
        "canvas_size": [cw, ch],
        "fill": normalize_hex_color(spec.get("fill", "#F2B830")),
        "fill_end": normalize_hex_color(fill_end) if fill_end else None,
        "stroke": normalize_hex_color(spec.get("stroke", "#14181A00")),
        "stroke_width": max(0, int(spec.get("stroke_width", 0))),
        "stripe_pitch": max(8, int(spec.get("stripe_pitch", 64))),
        "stripe_ratio": round(float(spec.get("stripe_ratio", 0.5)), 3),
        "stripe_angle": round(float(spec.get("stripe_angle", 45.0)), 2),
        "corner_radius": max(0, int(spec.get("corner_radius", 0))),
        "secondary_gap": max(2, int(spec.get("secondary_gap", 14))),
        "secondary_ratio": round(float(spec.get("secondary_ratio", 0.25)), 3),
    }


def camera_tuple(camera: Any) -> tuple[float, ...]:
    """Validate JSON input before using a camera as a cached view key."""
    if (not isinstance(camera, (list, tuple)) or len(camera) != 6
            or not all(isinstance(v, (float, int, np.integer, np.floating)) and
                       not isinstance(v, bool) and math.isfinite(v) for v in camera)
            or camera[-1] <= 0 or abs(camera[1]) > 90):
        raise ValueError("图层投影 camera 参数无效")
    return tuple(map(float, camera))


def normalize_node(raw: dict[str, Any], groups: dict[str, tuple[str, ...]] | None = None) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError("图层节点必须是对象")
    kind = raw.get("kind")
    if kind not in NODE_KINDS:
        raise ValueError(f"未知的图层节点类型：{kind!r}")
    blend_mode = raw.get("blend_mode", "normal")
    if blend_mode not in BLEND_MODES:
        raise ValueError(f"不支持的混合模式：{blend_mode}")
    opacity = float(raw.get("opacity", 1.0))
    if not 0.0 <= opacity <= 1.0:
        raise ValueError("图层不透明度 opacity 须在 0.0–1.0 之间")
    detail_preserve = float(raw.get("detail_preserve", 0.0))
    if not 0.0 <= detail_preserve <= 1.0:
        raise ValueError("detail_preserve 须在 0.0–1.0 之间")

    node: dict[str, Any] = {
        "id": str(raw.get("id") or new_id(kind)),
        "kind": kind,
        "name": str(raw.get("name") or kind).strip() or kind,
        "visible": bool(raw.get("visible", True)),
        "solo": bool(raw.get("solo", False)),
        "locked": bool(raw.get("locked", False)),
        "opacity": round(opacity, 4),
        "blend_mode": blend_mode,
        "detail_preserve": round(detail_preserve, 4),
        "scope": normalize_scope(raw.get("scope", ""), groups),
        "material": normalize_material(raw.get("material")),
    }
    if kind == "folder":
        children = raw.get("children", [])
        if not isinstance(children, list):
            raise ValueError("文件夹节点的 children 须为数组")
        node["expanded"] = bool(raw.get("expanded", True))
        node["children"] = [normalize_node(child, groups) for child in children]
        return node

    if kind == "fill_recolor":
        node["color_spec"] = normalize_color_spec(raw.get("color_spec"))
        return node

    # Projected kinds: decal, tile, text, shape
    view = raw.get("view", "右侧")
    camera = raw.get("camera")
    if camera is not None:
        camera = [round(v, 5) for v in camera_tuple(camera)]
    elif view not in VIEWS:
        raise ValueError(f"未提供有效 camera 时，view 须为预设视角之一：{view}")

    width = int(raw.get("width", 200))
    height = raw.get("height")
    if height is not None:
        height = int(height)
        if not 1 <= height <= 6400:
            raise ValueError("height 须在 1–6400 像素之间")
    if not 1 <= width <= 6400:
        raise ValueError("width 须在 1–6400 像素之间")
    x = float(raw.get("x", CANVAS[0] / 2))
    y = float(raw.get("y", CANVAS[1] / 2))
    angle = float(raw.get("angle", 0.0))
    if not all(math.isfinite(v) for v in (x, y, angle)):
        raise ValueError("图层坐标或角度无效")

    node.update({
        "view": str(view),
        "x": round(x, 2),
        "y": round(y, 2),
        "width": width,
        "height": height,
        "angle": round(angle % 360.0, 3),
        "flip_x": bool(raw.get("flip_x", False)),
        "flip_y": bool(raw.get("flip_y", False)),
        "mirror": bool(raw.get("mirror", False)),
        "crop": normalize_box4(raw.get("crop"), low=0.0, high=0.49, field="crop"),
        "feather": normalize_box4(raw.get("feather"), low=0.0, high=0.5, field="feather"),
        "normal_falloff": normalize_falloff(raw.get("normal_falloff")),
    })
    if camera is not None:
        node["camera"] = camera

    if kind in ("decal", "tile"):
        asset_id = raw.get("asset_id")
        if not isinstance(asset_id, str) or not asset_id.strip():
            raise ValueError(f"{kind} 图层缺少有效的 asset_id")
        node["asset_id"] = asset_id
    elif kind == "text":
        node["text_spec"] = normalize_text_spec(raw.get("text_spec"))
    elif kind == "shape":
        node["shape_spec"] = normalize_shape_spec(raw.get("shape_spec"))
    return node


@lru_cache(maxsize=32)
def missing_placeholder(label: str, size: tuple[int, int] = (512, 512)) -> Image.Image:
    width, height = max(64, size[0]), max(64, size[1])
    img = Image.new("RGBA", (width, height), (28, 32, 36, 235))
    draw = ImageDraw.Draw(img)
    cell = max(16, min(width, height) // 8)
    for row in range(0, height, cell):
        for col in range(0, width, cell):
            if ((row // cell) + (col // cell)) % 2 == 0:
                draw.rectangle((col, row, min(width, col + cell), min(height, row + cell)),
                               fill=(196, 48, 122, 220))
    border = max(3, min(width, height) // 48)
    draw.rectangle((border, border, width - border - 1, height - border - 1),
                   outline=(255, 210, 96, 255), width=border)
    caption = f"MISSING\n{label[:28]}"
    try:
        font = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", max(14, min(width, height) // 12))
    except OSError:
        font = ImageFont.load_default()
    draw.multiline_text((width // 2, height // 2), caption, fill=(255, 255, 255, 255),
                        font=font, anchor="mm", align="center", stroke_width=2, stroke_fill=(15, 18, 20, 255))
    return img


def _resolve_candidate_file(path_str: str, base_dirs: tuple[Path, ...]) -> Path | None:
    if not path_str:
        return None
    candidate = Path(path_str)
    if candidate.is_absolute() and candidate.is_file():
        return candidate.resolve()
    for base in base_dirs:
        if base is not None:
            probe = (base / candidate).resolve()
            if probe.is_file():
                return probe
    return None


def register_asset_file(project: dict[str, Any], file_path: str | Path, *,
                        bundle_dir: Path | None = None, copy_to_bundle: bool = False,
                        allow_missing: bool = True) -> str:
    """Register an external image into project['assets'] (deduplicating by SHA-256) and return asset_id."""
    assets = project.setdefault("assets", {})
    search_bases = tuple(b for b in (bundle_dir, ROOT) if b is not None)
    resolved = _resolve_candidate_file(str(file_path), search_bases)
    if resolved is None:
        if not allow_missing:
            raise FileNotFoundError(f"找不到素材文件：{file_path}")
        # Register as offline/missing placeholder so legacy broken projects still open cleanly!
        stem = Path(file_path).name or "missing.png"
        for existing_id, rec in assets.items():
            if rec.get("missing") and rec.get("source_path") == str(file_path):
                return existing_id
        asset_id = f"asset_missing_{hashlib.sha256(str(file_path).encode('utf-8')).hexdigest()[:10]}"
        assets[asset_id] = {
            "id": asset_id,
            "name": stem,
            "sha256": None,
            "bundle_path": None,
            "source_path": str(file_path),
            "width": 512,
            "height": 512,
            "missing": True,
        }
        return asset_id

    return register_asset_bytes(project, resolved.read_bytes(), resolved.name, source=resolved,
                                bundle_dir=bundle_dir if copy_to_bundle else None)


def register_asset_bytes(project: dict[str, Any], raw: bytes, name: str, *,
                         source: Path | None = None, bundle_dir: Path | None = None, replace_id: str | None = None) -> str:
    """Validate uploads before writing them. Store the original encoded file once."""
    assets = project.setdefault("assets", {})
    if replace_id is not None and replace_id not in assets:
        raise KeyError(f"工程中不存在素材 ID：{replace_id}")
    if Path(name).name != name:
        raise ValueError("Invalid asset filename")
    with open_texture(io.BytesIO(raw), dds=Path(name).suffix.lower() == ".dds") as image:
        width, height = image.size
    digest = hashlib.sha256(raw).hexdigest()
    if replace_id is None:
        for existing_id, rec in assets.items():
            if rec.get("sha256") == digest and not rec.get("missing"):
                if bundle_dir is not None and not rec.get("bundle_path"):
                    _archive_bytes_into_bundle(rec, raw, name, bundle_dir)
                return existing_id

    if source is None and bundle_dir is None:
        directory = ROOT / "work/uploaded_assets"
        directory.mkdir(parents=True, exist_ok=True)
        source = directory / f"{digest[:12]}_{name}"
        source.write_bytes(raw)
    asset_id = replace_id or f"asset_{digest[:12]}"
    # Relinking keeps the old ID. Reimporting the original must not replace the edit.
    if replace_id is None and asset_id in assets and assets[asset_id].get("sha256") != digest:
        asset_id = new_id("asset")
    rec = {
        "id": asset_id,
        "name": name,
        "sha256": digest,
        "bundle_path": None,
        "source_path": reference(source) if source else None,
        "width": width,
        "height": height,
        "missing": False,
    }
    if bundle_dir is not None:
        _archive_bytes_into_bundle(rec, raw, name, bundle_dir)
    assets[asset_id] = rec
    return asset_id


def _archive_bytes_into_bundle(rec: dict[str, Any], raw: bytes, original_name: str, bundle_dir: Path) -> None:
    assets_dir = bundle_dir / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)
    ext = Path(original_name).suffix.lower() or ".png"
    safe_stem = sanitize_filename(Path(original_name).stem, "asset")
    rel = f"assets/{rec['sha256'][:12]}_{safe_stem}{ext}"
    target = bundle_dir / rel
    if not target.is_file():
        with tempfile.NamedTemporaryFile(dir=assets_dir, delete=False) as tmp:
            tmp_path = Path(tmp.name)
            tmp.write(raw)
        os.replace(tmp_path, target)
    rec["bundle_path"] = rel
    rec["missing"] = False


@lru_cache(maxsize=64)
def _decode_bytes_rgba(raw: bytes) -> Image.Image:
    with open_texture(io.BytesIO(raw), dds=raw.startswith(b"DDS ")) as img:
        return img.convert("RGBA")


def asset_files(rec: dict[str, Any], bundle_dir: Path | None):
    bases = tuple(b for b in (bundle_dir, ROOT) if b is not None)
    for key in ("bundle_path", "source_path"):
        found = _resolve_candidate_file(rec.get(key), bases)
        if found is not None:
            yield found


def resolve_asset_image(project: dict[str, Any], asset_id: str, bundle_dir: Path | None = None) -> Image.Image:
    rec = project.get("assets", {}).get(asset_id)
    if not rec:
        return missing_placeholder(asset_id)
    for found in asset_files(rec, bundle_dir):
        try:
            rec["missing"] = False
            # Do not pin dozens of 4K/8K atlases and their encoded bytes in the decal cache.
            if rec.get("width", 0) * rec.get("height", 0) > 1024**2:
                with open_texture(found) as image:
                    return image.convert("RGBA")
            return _decode_bytes_rgba(found.read_bytes())
        except (OSError, ValueError, NotImplementedError):
            continue
    rec["missing"] = True
    size = (int(rec.get("width", 512)), int(rec.get("height", 512)))
    return missing_placeholder(rec.get("name", asset_id), size)


def relink_asset(project: dict[str, Any], asset_id: str, new_file_path: str | Path,
                 bundle_dir: Path | None = None) -> dict[str, Any]:
    """Relink a missing asset or replace footage (PR Replace Footage) across all referencing layers."""
    target = Path(new_file_path).resolve()
    if not target.is_file():
        raise FileNotFoundError(f"找不到替换素材文件：{target}")
    register_asset_bytes(project, target.read_bytes(), target.name, source=target, bundle_dir=bundle_dir, replace_id=asset_id)
    return project["assets"][asset_id]


def iter_nodes(nodes: list[dict[str, Any]], parent_folder: dict[str, Any] | None = None):
    for index, node in enumerate(nodes):
        yield node, parent_folder, index
        if node.get("kind") == "folder":
            yield from iter_nodes(node.get("children", []), node)


def find_node(nodes: list[dict[str, Any]], node_id: str) -> tuple[dict[str, Any], list[dict[str, Any]], int] | None:
    for idx, node in enumerate(nodes):
        if node.get("id") == node_id:
            return node, nodes, idx
        if node.get("kind") == "folder":
            found = find_node(node.get("children", []), node_id)
            if found is not None:
                return found
    return None


def count_asset_usages(nodes: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for node, _, _ in iter_nodes(nodes):
        aid = node.get("asset_id")
        if aid:
            counts[aid] = counts.get(aid, 0) + 1
    return counts


def flatten_render_stack(project: dict[str, Any]) -> list[dict[str, Any]]:
    """Flatten nested folders & layers into bottom-to-top effective render records.

    Semantics:
    - Hidden folders hide all descendants.
    - If ANY node in the tree has solo=True, a visible leaf renders iff it (or one of its ancestor folders)
      is marked solo=True, OR one of its descendant leaves (Not applicable to leaves) is soloed.
    - Folder opacity multiplies down to children.
    - Folder scope forms a scope_chain from outermost folder to leaf so child layers are clipped to folder bounds.
    """
    nodes = project.get("nodes", [])
    any_solo = any(bool(n.get("solo")) for n, _, _ in iter_nodes(nodes))
    out: list[dict[str, Any]] = []

    def walk(items: list[dict[str, Any]], ancestors_visible: bool, ancestors_solo: bool,
             opacity_mul: float, scope_chain: tuple[Any, ...], folder_material: dict[str, Any] | None) -> None:
        for node in items:
            vis = ancestors_visible and bool(node.get("visible", True))
            is_solo = ancestors_solo or bool(node.get("solo", False))
            eff_opacity = opacity_mul * float(node.get("opacity", 1.0))
            own_scope = node.get("scope", "")
            next_chain = (*scope_chain, own_scope) if own_scope else scope_chain
            own_mat = node.get("material")
            eff_mat = own_mat if (own_mat and own_mat.get("mode", "inherit") != "inherit") else (folder_material or own_mat)

            if node.get("kind") == "folder":
                walk(node.get("children", []), vis, is_solo, eff_opacity, next_chain, eff_mat)
            else:
                if not vis or eff_opacity <= 0.0:
                    continue
                if any_solo and not is_solo:
                    continue
                flat = copy.deepcopy(node)
                flat["effective_opacity"] = round(eff_opacity, 5)
                flat["scope_chain"] = list(next_chain)
                flat["effective_material"] = normalize_material(eff_mat)
                out.append(flat)

    walk(nodes, True, False, 1.0, (), None)
    return out


def resolve_scope_chain_faces(model: Any, scope_chain: list[Any] | tuple[Any, ...],
                              groups: dict[str, Any] | None = None) -> tuple[np.ndarray, bool]:
    """Return (sorted_face_indices, protect_shared_outside_texels) for an inherited scope_chain."""
    groups = groups or {}
    if not scope_chain:
        all_paint = np.flatnonzero(model.part >= 0)
        return all_paint, False

    current_faces: np.ndarray | None = None
    protect_shared = False
    for raw_scope in scope_chain:
        if not raw_scope:
            continue
        resolved = raw_scope
        if isinstance(raw_scope, str) and raw_scope.startswith("组合/"):
            gname = raw_scope[3:]
            if gname not in groups:
                raise ValueError(f"找不到命名分区：{gname}")
            resolved = tuple(groups[gname])
            protect_shared = True
        elif isinstance(raw_scope, (list, tuple)):
            resolved = block_union(raw_scope)
            protect_shared = True
        faces = model.scoped_faces(resolved)
        faces = faces[model.part[faces] >= 0]
        current_faces = faces if current_faces is None else np.intersect1d(current_faces, faces, assume_unique=True)

    if current_faces is None:
        return np.flatnonzero(model.part >= 0), False
    return current_faces, protect_shared


def effective_scope_masks(model: Any, scope_chain: list[Any] | tuple[Any, ...],
                          groups: dict[str, Any] | None = None,
                          target_sizes: dict[str, tuple[int, int]] | None = None) -> dict[str, np.ndarray]:
    """Compute boolean writable UV masks per vehicle part for a scope_chain, deducting shared outside texels if protected."""
    faces, protect_shared = resolve_scope_chain_faces(model, scope_chain, groups)
    masks: dict[str, np.ndarray] = {}
    if not len(faces):
        return masks
    for slot in np.unique(model.part[faces]):
        if slot < 0:
            continue
        part = model.vehicle.parts[slot]
        size = (target_sizes or {}).get(part) or model.vehicle.size(part)
        local = faces[model.part[faces] == slot]
        all_slot_faces = np.flatnonzero(model.part == slot)
        if len(local) == len(all_slot_faces) and not protect_shared:
            masks[part] = np.ones((size[1], size[0]), dtype=bool)
            continue
        selected_cov = model.texel_coverage(local, size)
        selected = selected_cov > 0
        if protect_shared:
            total_cov = model.atlas_coverage(slot) if size == model.vehicle.size(part) else model.texel_coverage(all_slot_faces, size)
            masks[part] = selected & (selected_cov == total_cov)
        else:
            masks[part] = selected
    return masks


def migrate_legacy_to_v3(legacy_data: dict[str, Any], *, source_path: Path | None = None,
                         bundle_dir: Path | None = None) -> dict[str, Any]:
    """Upgrade a plz05-projection-1 or vehicle-studio-2 dictionary into a normalized vehicle-studio-3 project."""
    raw_groups = legacy_data.get("groups", {})
    groups: dict[str, list[str]] = {}
    tuple_groups: dict[str, tuple[str, ...]] = {}
    for gname, members in raw_groups.items():
        unioned = block_union(members)
        groups[gname] = list(unioned)
        tuple_groups[gname] = unioned

    veh_cfg = legacy_data.get("vehicle", "plz05")
    vehicle = Vehicle(veh_cfg)
    proj_name = source_path.stem if source_path else vehicle.name
    safe_veh = sanitize_filename(vehicle.blk.stem, "vehicle")
    safe_proj = sanitize_filename(proj_name, "skin")

    project: dict[str, Any] = {
        "format": FORMAT_V3,
        "canvas": list(CANVAS),
        "name": proj_name,
        "install_name": f"LiveryStudio_{safe_veh}_{safe_proj}",
        "bake_resolution": "native",
        "texture_format": "tga",
        "vehicle": vehicle.config,
        "assets": {},
        "groups": groups,
        "active_group": legacy_data.get("active_group"),
        "bookmarks": [],
        "guides": [],
        "snapshots": [],
        "nodes": [],
    }

    for idx, layer in enumerate(legacy_data.get("layers", [])):
        asset_ref = layer["asset"]
        asset_id = register_asset_file(project, asset_ref, bundle_dir=bundle_dir, copy_to_bundle=bundle_dir is not None)
        is_tile = bool(layer.get("tile"))
        raw_scope = layer.get("scope", "")
        if isinstance(raw_scope, (list, tuple)):
            unioned_scope = block_union(raw_scope)
            matched_group = next((f"组合/{k}" for k, v in tuple_groups.items() if v == unioned_scope), None)
            norm_scope: Any = matched_group if matched_group else list(unioned_scope)
        else:
            norm_scope = raw_scope

        width = int(layer.get("width", project["assets"][asset_id]["width"] if is_tile else 200))
        node_raw: dict[str, Any] = {
            "id": f"layer_{idx + 1:03d}",
            "kind": "tile" if is_tile else "decal",
            "name": Path(asset_ref).stem or f"图层 {idx + 1}",
            "visible": True,
            "solo": False,
            "locked": False,
            "opacity": float(layer.get("opacity", 1.0)) if is_tile else float(layer.get("opacity", 1.0)),
            "blend_mode": "normal",
            "detail_preserve": 0.0,
            "scope": norm_scope,
            "material": default_material(),
            "asset_id": asset_id,
            "view": layer.get("view", "自由轨道" if "camera" in layer else "右侧"),
            "x": float(layer.get("x", 0.0 if is_tile else CANVAS[0] / 2)),
            "y": float(layer.get("y", 0.0 if is_tile else CANVAS[1] / 2)),
            "width": width,
            "height": None,
            "angle": float(layer.get("angle", 0.0)),
            "flip_x": False,
            "flip_y": False,
            "mirror": bool(layer.get("mirror", False)),
            "crop": [0.0, 0.0, 0.0, 0.0],
            "feather": [0.0, 0.0, 0.0, 0.0],
            "normal_falloff": [70.0, 88.0],
        }
        if "camera" in layer:
            node_raw["camera"] = list(layer["camera"])
        else:
            node_raw["camera"] = list(vehicle_fitted_camera(vehicle, node_raw["view"], norm_scope, tuple_groups))
        project["nodes"].append(normalize_node(node_raw, tuple_groups))

    return project


def vehicle_fitted_camera(vehicle: Vehicle, view_name: str, scope: Any,
                          tuple_groups: dict[str, tuple[str, ...]]) -> tuple[float, ...]:
    from projection import Model

    model = Model(vehicle)
    target_scope: Any = ""
    if isinstance(scope, str) and scope.startswith("组合/"):
        target_scope = tuple_groups.get(scope[3:], "")
    elif isinstance(scope, list):
        target_scope = block_union(scope)
    elif isinstance(scope, str):
        target_scope = scope
    return model.fitted(view_name if view_name in VIEWS else "右前斜视", target_scope)


def create_empty_v3(vehicle_spec: Any, name: str = "未命名涂装") -> dict[str, Any]:
    vehicle = Vehicle(vehicle_spec)
    safe_veh = sanitize_filename(vehicle.blk.stem, "vehicle")
    safe_proj = sanitize_filename(name, "skin")
    return {
        "format": FORMAT_V3,
        "canvas": list(CANVAS),
        "name": name,
        "install_name": f"LiveryStudio_{safe_veh}_{safe_proj}",
        "bake_resolution": "native",
        "texture_format": "tga",
        "vehicle": vehicle.config,
        "assets": {},
        "groups": {},
        "active_group": None,
        "bookmarks": [],
        "guides": [],
        "snapshots": [],
        "nodes": [],
    }


def validate_v3(data: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(data, dict) or data.get("format") != FORMAT_V3:
        raise ValueError("不是有效的 vehicle-studio-3 工程数据")
    if data.get("canvas") != list(CANVAS):
        raise ValueError("工程画布尺寸不匹配 1600x960")
    bake_res = data.get("bake_resolution", "native")
    if bake_res not in BAKE_RESOLUTIONS:
        raise ValueError(f"不支持的烘焙分辨率档位：{bake_res}")
    texture_format = data.get("texture_format", "tga")
    if texture_format not in TEXTURE_FORMATS:
        raise ValueError(f"不支持的贴图格式：{texture_format}")

    raw_groups = data.get("groups", {})
    if not isinstance(raw_groups, dict):
        raise ValueError("groups 必须为字典")
    groups: dict[str, list[str]] = {}
    tuple_groups: dict[str, tuple[str, ...]] = {}
    for gname, members in raw_groups.items():
        if not isinstance(gname, str) or not gname.strip():
            raise ValueError("分区名不能为空")
        u = block_union(members)
        groups[gname] = list(u)
        tuple_groups[gname] = u

    active_group = data.get("active_group")
    if active_group is not None and active_group not in groups:
        active_group = None

    raw_assets = data.get("assets", {})
    if not isinstance(raw_assets, dict):
        raise ValueError("assets 必须为字典")
    assets: dict[str, dict[str, Any]] = {}
    for aid, rec in raw_assets.items():
        if not isinstance(rec, dict):
            raise ValueError(f"无效的素材记录：{aid}")
        assets[aid] = {
            "id": str(rec.get("id") or aid),
            "name": str(rec.get("name") or aid),
            "sha256": rec.get("sha256"),
            "bundle_path": rec.get("bundle_path"),
            "source_path": rec.get("source_path"),
            "width": max(1, int(rec.get("width", 512))),
            "height": max(1, int(rec.get("height", 512))),
            "missing": bool(rec.get("missing", False)),
        }

    bookmarks = []
    for bm in data.get("bookmarks", []):
        if not isinstance(bm, dict) or "camera" not in bm:
            raise ValueError("无效的相机书签")
        cam = bm["camera"]
        if not isinstance(cam, (list, tuple)) or len(cam) != 6 or not all(map(math.isfinite, cam)) or cam[-1] <= 0:
            raise ValueError("书签相机参数无效")
        bookmarks.append({
            "id": str(bm.get("id") or new_id("bm")),
            "name": str(bm.get("name") or "相机位").strip() or "相机位",
            "camera": [round(float(x), 5) for x in cam],
        })

    guides = []
    for g in data.get("guides", []):
        if not isinstance(g, dict) or g.get("axis") not in ("h", "v", "line"):
            raise ValueError("参考线格式无效")
        entry: dict[str, Any] = {"id": str(g.get("id") or new_id("guide")), "axis": g["axis"]}
        if g["axis"] in ("h", "v"):
            entry["position"] = round(float(g.get("position", 0.0)), 2)
        else:
            pts = g.get("points", [0, 0, 1600, 960])
            if not isinstance(pts, (list, tuple)) or len(pts) != 4:
                raise ValueError("斜向参考线须包含 [x1, y1, x2, y2]")
            entry["points"] = [round(float(p), 2) for p in pts]
        guides.append(entry)

    nodes = [normalize_node(n, tuple_groups) for n in data.get("nodes", [])]

    snapshots = []
    for snap in data.get("snapshots", []):
        if isinstance(snap, dict) and isinstance(snap.get("nodes"), list):
            snapshots.append({
                "id": str(snap.get("id") or new_id("snap")),
                "name": str(snap.get("name") or "快照"),
                "created_at": str(snap.get("created_at") or datetime.now(timezone.utc).isoformat()),
                "nodes": [normalize_node(n, tuple_groups) for n in snap["nodes"]],
            })

    veh = data.get("vehicle", "plz05")
    name = str(data.get("name") or "未命名涂装").strip() or "未命名涂装"
    install_name = sanitize_filename(str(data.get("install_name") or f"LiveryStudio_{name}"), "LiveryStudio_skin")

    return {
        "format": FORMAT_V3,
        "canvas": list(CANVAS),
        "name": name,
        "install_name": install_name,
        "bake_resolution": bake_res,
        "texture_format": texture_format,
        "vehicle": veh,
        "assets": assets,
        "groups": groups,
        "active_group": active_group,
        "bookmarks": bookmarks,
        "guides": guides,
        "snapshots": snapshots,
        "nodes": nodes,
    }


def _tolerant_read_legacy_json(raw_dict: dict[str, Any]) -> dict[str, Any]:
    """Read legacy v1/v2 JSON even if one of the referenced asset files was moved or renamed on disk."""
    try:
        with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8", delete=False) as tmp:
            tmp_path = Path(tmp.name)
            json.dump(raw_dict, tmp, ensure_ascii=False)
        try:
            return read_project(tmp_path)
        finally:
            tmp_path.unlink(missing_ok=True)
    except OSError:
        # Missing asset file on disk! Validate structure without requiring external file existence.
        if raw_dict.get("format") not in ("plz05-projection-1", "vehicle-studio-2"):
            raise ValueError("不支持的旧版工程格式")
        return raw_dict


def load_project_v3(path: str | Path) -> tuple[dict[str, Any], Path | None, str]:
    """Load a v3 bundle directory, v3 project.json, .livery.zip, or legacy v1/v2 .json.

    Returns (normalized_v3_dict, bundle_dir_or_None, revision_sha256).
    """
    target = Path(path).resolve()
    bundle_dir: Path | None = None

    if target.is_dir():
        manifest = target / "project.json"
        if not manifest.is_file():
            raise FileNotFoundError(f"工程目录中缺少 project.json：{target}")
        raw_bytes = manifest.read_bytes()
        bundle_dir = target
    elif target.is_file() and target.name.lower().endswith(".zip"):
        # Unpack portable .livery.zip next to the archive or in a staging folder
        dest = target.parent / target.name[:-4]
        if not dest.name.endswith(".livery"):
            dest = target.parent / (dest.name + ".livery")
        bundle_dir = import_portable_bundle_zip(target, dest)
        raw_bytes = (bundle_dir / "project.json").read_bytes()
    elif target.is_file():
        raw_bytes = target.read_bytes()
        if target.name == "project.json":
            bundle_dir = target.parent
    else:
        raise FileNotFoundError(f"找不到涂装工程：{target}")

    revision = hashlib.sha256(raw_bytes).hexdigest()
    parsed = json.loads(raw_bytes.decode("utf-8"))
    if not isinstance(parsed, dict):
        raise ValueError("工程文件内容不是 JSON 对象")

    if parsed.get("format") == FORMAT_V3:
        project = validate_v3(parsed)
        # Resolve vehicle paths relative to bundle_dir if archived base exists
        if bundle_dir is not None and isinstance(project["vehicle"], dict):
            veh = dict(project["vehicle"])
            for key in ("template", "blk", "model"):
                if key in veh:
                    rel_cand = (bundle_dir / veh[key]).resolve()
                    if rel_cand.exists():
                        veh[key] = str(rel_cand)
            project["vehicle"] = veh
        # Refresh missing status on assets
        for rec in project["assets"].values():
            rec["missing"] = not any(asset_files(rec, bundle_dir))
        return project, bundle_dir, revision

    if parsed.get("format") in ("plz05-projection-1", "vehicle-studio-2"):
        legacy = _tolerant_read_legacy_json(parsed)
        project = migrate_legacy_to_v3(legacy, source_path=target, bundle_dir=None)
        return project, None, revision

    raise ValueError(f"不支持的涂装方案版本：{parsed.get('format')!r}")


def _archive_community_base(vehicle: Vehicle, bundle_dir: Path) -> dict[str, Any]:
    """If vehicle uses an external community_base template, archive its TGA/BLK into bundle_dir/base/."""
    cfg = copy.deepcopy(vehicle.config)
    if not cfg.get("community_base"):
        return cfg
    base_dir = bundle_dir / "base"
    base_dir.mkdir(parents=True, exist_ok=True)
    for filename in vehicle.files:
        src = vehicle.template / filename
        dst = base_dir / filename
        if src.is_file() and (not dst.is_file() or src.stat().st_size != dst.stat().st_size):
            shutil.copy2(src, dst)
    blk_dst = base_dir / vehicle.blk.name
    if vehicle.blk.is_file() and vehicle.blk.resolve() != blk_dst.resolve():
        shutil.copy2(vehicle.blk, blk_dst)
    cfg["template"] = "base"
    cfg["blk"] = f"base/{vehicle.blk.name}"
    return cfg


def save_project_v3(project: dict[str, Any], destination: str | Path, *,
                    source_bundle: Path | None = None, allow_existing: bool = True) -> tuple[Path, str]:
    """Save a self-contained v3 bundle directory (<name>.livery/project.json + assets/ + optional base/)."""
    dest = Path(destination).resolve()
    if dest.suffix.lower() == ".json":
        bundle_dir = dest.parent if dest.name == "project.json" else dest.with_suffix(".livery")
    else:
        bundle_dir = dest if dest.name.endswith(".livery") else dest.parent / (dest.name + ".livery")

    if not allow_existing and bundle_dir.exists() and bundle_dir != source_bundle:
        raise FileExistsError("此处已有同名工程，请换一个名称或选择新目录。")
    normalized = validate_v3(copy.deepcopy(project))
    bundle_dir.mkdir(parents=True, exist_ok=True)

    # Archive all available assets into bundle_dir/assets/ by SHA-256
    for rec in normalized["assets"].values():
        found = next(asset_files(rec, source_bundle or bundle_dir), None)
        if found is not None:
            raw = found.read_bytes()
            rec["sha256"] = rec.get("sha256") or hashlib.sha256(raw).hexdigest()
            _archive_bytes_into_bundle(rec, raw, rec["name"], bundle_dir)
        else:
            rec["missing"] = True

    # Archive community skin base if present
    vehicle = Vehicle(normalized["vehicle"])
    normalized["vehicle"] = _archive_community_base(vehicle, bundle_dir)

    raw_json = json.dumps(normalized, ensure_ascii=False, indent=2, allow_nan=False).encode("utf-8")
    manifest = bundle_dir / "project.json"
    with tempfile.NamedTemporaryFile(dir=bundle_dir, delete=False) as tmp:
        tmp_path = Path(tmp.name)
        tmp.write(raw_json)
    os.replace(tmp_path, manifest)
    return bundle_dir, hashlib.sha256(raw_json).hexdigest()


def export_portable_bundle_zip(bundle_dir: str | Path, zip_path: str | Path) -> Path:
    bundle = Path(bundle_dir).resolve()
    if not (bundle / "project.json").is_file():
        raise FileNotFoundError(f"不是有效的 .livery 工程目录：{bundle}")
    out_zip = Path(zip_path).resolve()
    out_zip.parent.mkdir(parents=True, exist_ok=True)
    root_folder = bundle.name
    with tempfile.NamedTemporaryFile(dir=out_zip.parent, suffix=".zip", delete=False) as tmp:
        tmp_zip = Path(tmp.name)
    try:
        with zipfile.ZipFile(tmp_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for file in sorted(bundle.rglob("*")):
                if file.is_file():
                    rel = file.relative_to(bundle).as_posix()
                    zf.write(file, f"{root_folder}/{rel}")
        os.replace(tmp_zip, out_zip)
    finally:
        tmp_zip.unlink(missing_ok=True)
    return out_zip


def import_portable_bundle_zip(zip_path: str | Path, destination_dir: str | Path) -> Path:
    from studio_game_actions import safe_path

    src_zip = Path(zip_path).resolve()
    requested = Path(destination_dir).absolute()
    dest = requested
    dest.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(src_zip, "r") as zf:
        infos = [info for info in zf.infolist() if not info.is_dir()]
        if not infos or len(infos) > 5000:
            raise ValueError("便携工程压缩包为空或文件数量过多")
        parsed_paths = [safe_path(info.filename) for info in infos]
        # Strip common single top-level folder if present
        roots = {p.parts[0] for p in parsed_paths}
        strip_first = len(roots) == 1 and any(len(p.parts) > 1 and p.parts[1] == "project.json" for p in parsed_paths)
        with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".bundle-") as stage_root:
            stage = Path(stage_root) / "extracted"
            stage.mkdir()
            total_bytes = 0
            for info, rel_posix in zip(infos, parsed_paths):
                total_bytes += info.file_size
                if info.file_size > 512 * 1024**2 or total_bytes > 2048 * 1024**2:
                    raise ValueError("便携工程压缩包文件体积超出安全上限")
                rel = Path(*rel_posix.parts[1:]) if strip_first else Path(*rel_posix.parts)
                out_file = (stage / rel).resolve()
                if not out_file.is_relative_to(stage):
                    raise ValueError(f"压缩包包含越界路径：{info.filename}")
                out_file.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info) as src_stream, out_file.open("wb") as dst_stream:
                    shutil.copyfileobj(src_stream, dst_stream)
            if not (stage / "project.json").is_file():
                raise ValueError("便携工程压缩包内缺少 project.json")
            # Opening an archive must never replace a newer sibling project.
            copy_id = 2
            while dest.exists() or dest.is_symlink():
                dest = requested.with_name(f"{requested.stem} ({copy_id}){requested.suffix}")
                copy_id += 1
            stage.rename(dest)
    return dest
