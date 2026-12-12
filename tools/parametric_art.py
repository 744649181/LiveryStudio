"""Supersampled parametric text/plate and geometric stripe/hazard rasterizer + built-in element catalog."""
from __future__ import annotations

import hashlib
import json
import math
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from make_elements import FONTS
from project_v3 import normalize_shape_spec, normalize_text_spec, parse_hex_color
from projection import ROOT

FALLBACK_FONT_PATHS = (
    "C:/Windows/Fonts/msyhbd.ttc",
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/simhei.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    "C:/Windows/Fonts/arial.ttf",
)


def list_available_fonts() -> list[dict[str, str]]:
    labels = {
        "msyh": "微软雅黑 (Microsoft YaHei)",
        "simhei": "黑体 (SimHei)",
        "simkai": "楷体 (KaiTi)",
        "FZSTK": "方正舒体 (FZShuTi)",
        "FZYTK": "方正姚体 (FZYaoTi)",
        "STKAITI": "华文楷体 (STKaiti)",
        "STXINGKA": "华文行楷 (STXingkai)",
        "impact": "Impact (战术编号粗体)",
        "arialn": "Arial Narrow (窄体工业编号)",
        "arialbd": "Arial Bold (标准西文粗体)",
    }
    available = []
    for key, path_str in FONTS.items():
        if Path(path_str).is_file():
            available.append({"id": key, "label": labels.get(key, key), "path": path_str})
    if not available:
        available.append({"id": "default", "label": "默认字体 (System Default)", "path": ""})
    return available


@lru_cache(maxsize=64)
def _load_font(font_key: str, pixel_size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = []
    if font_key in FONTS:
        candidates.append(FONTS[font_key])
    elif Path(font_key).is_file():
        candidates.append(font_key)
    candidates.extend(FALLBACK_FONT_PATHS)
    for cand in candidates:
        if Path(cand).is_file():
            try:
                return ImageFont.truetype(cand, max(8, pixel_size))
            except OSError:
                continue
    return ImageFont.load_default()


def _linear_gradient_rgba(width: int, height: int, start_rgba: tuple[int, int, int, int],
                          end_rgba: tuple[int, int, int, int], vertical: bool = False) -> Image.Image:
    t = np.linspace(0.0, 1.0, height if vertical else width, dtype=np.float32)
    c0 = np.array(start_rgba, dtype=np.float32)
    c1 = np.array(end_rgba, dtype=np.float32)
    ramp = np.rint(c0[None, :] * (1.0 - t[:, None]) + c1[None, :] * t[:, None]).clip(0, 255).astype(np.uint8)
    if vertical:
        arr = np.broadcast_to(ramp[:, None, :], (height, width, 4)).copy()
    else:
        arr = np.broadcast_to(ramp[None, :, :], (height, width, 4)).copy()
    return Image.fromarray(arr, "RGBA")


def _rounded_mask(width: int, height: int, radius: int) -> Image.Image:
    mask = Image.new("L", (width, height), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, width - 1, height - 1), radius=min(radius, width // 2, height // 2), fill=255)
    return mask


@lru_cache(maxsize=128)
def _render_text_cached(spec_json: str) -> Image.Image:
    spec = json.loads(spec_json)
    ss = 2
    size = int(spec["size"]) * ss
    font = _load_font(spec["font"], size)
    stroke_w = int(spec["stroke_width"]) * ss
    letter_sp = int(spec["letter_spacing"]) * ss
    line_sp = int(spec["line_spacing"]) * ss
    pad_x, pad_y = int(spec["padding"][0]) * ss, int(spec["padding"][1]) * ss
    fill_rgba = parse_hex_color(spec["fill"])
    stroke_rgba = parse_hex_color(spec["stroke"]) if stroke_w > 0 else None

    lines = [line for line in str(spec["text"]).splitlines() if line] or [" "]
    probe_draw = ImageDraw.Draw(Image.new("RGBA", (8, 8)))

    if not spec["vertical"]:
        # Measure each horizontal line char-by-char if letter_spacing != 0, else whole line
        line_metrics = []
        for line in lines:
            if letter_sp == 0:
                bbox = probe_draw.textbbox((0, 0), line, font=font, stroke_width=stroke_w)
                line_metrics.append((line, bbox[2] - bbox[0], bbox[3] - bbox[1], -bbox[0], -bbox[1], None))
            else:
                chars = []
                total_w = 0
                max_h = 0
                for idx, ch in enumerate(line):
                    cb = probe_draw.textbbox((0, 0), ch, font=font, stroke_width=stroke_w)
                    cw, ch_h = cb[2] - cb[0], cb[3] - cb[1]
                    chars.append((ch, cw, ch_h, -cb[0], -cb[1]))
                    total_w += cw + (letter_sp if idx < len(line) - 1 else 0)
                    max_h = max(max_h, ch_h)
                line_metrics.append((line, max(1, total_w), max(1, max_h), 0, 0, chars))
        content_w = max(m[1] for m in line_metrics)
        content_h = sum(m[2] for m in line_metrics) + line_sp * max(0, len(line_metrics) - 1)
    else:
        # Vertical columns (right-to-left traditional or single column top-to-bottom)
        col_metrics = []
        for col in lines:
            chars = []
            col_w = 0
            col_h = 0
            for idx, ch in enumerate(col):
                cb = probe_draw.textbbox((0, 0), ch, font=font, stroke_width=stroke_w)
                cw, ch_h = cb[2] - cb[0], cb[3] - cb[1]
                chars.append((ch, cw, ch_h, -cb[0], -cb[1]))
                col_w = max(col_w, cw)
                col_h += ch_h + (letter_sp if idx < len(col) - 1 else max(2 * ss, size // 12))
            col_metrics.append((col_w, col_h, chars))
        content_w = sum(m[0] for m in col_metrics) + line_sp * max(0, len(col_metrics) - 1)
        content_h = max(m[1] for m in col_metrics)

    border_extra = (int(spec["plate_border_width"]) * 2 * ss + 12 * ss) if spec["plate"] else 8 * ss
    total_w = max(16, content_w + 2 * pad_x + border_extra)
    total_h = max(16, content_h + 2 * pad_y + border_extra)

    canvas = Image.new("RGBA", (total_w, total_h), (0, 0, 0, 0))
    if spec["plate"]:
        radius = int(spec["plate_radius"]) * ss
        p_fill = parse_hex_color(spec["plate_fill"])
        if spec.get("plate_gradient"):
            p_end = parse_hex_color(spec["plate_gradient"])
            grad = _linear_gradient_rgba(total_w, total_h, p_fill, p_end, vertical=True)
            mask = _rounded_mask(total_w, total_h, radius)
            plate_img = Image.new("RGBA", (total_w, total_h), (0, 0, 0, 0))
            plate_img.paste(grad, (0, 0), mask)
            canvas.alpha_composite(plate_img)
        else:
            ImageDraw.Draw(canvas).rounded_rectangle((0, 0, total_w - 1, total_h - 1), radius=radius, fill=p_fill)

        bw = int(spec["plate_border_width"]) * ss
        if bw > 0:
            b_col = parse_hex_color(spec["plate_border"])
            inset = max(bw // 2, 2)
            ImageDraw.Draw(canvas).rounded_rectangle(
                (inset, inset, total_w - 1 - inset, total_h - 1 - inset),
                radius=max(0, radius - inset),
                outline=b_col,
                width=bw,
            )

    draw = ImageDraw.Draw(canvas)
    origin_x = (total_w - content_w) // 2
    origin_y = (total_h - content_h) // 2

    if not spec["vertical"]:
        cur_y = origin_y
        for text_line, lw, lh, ox, oy, chars in line_metrics:
            line_x = origin_x + (content_w - lw) // 2
            if chars is None:
                draw.text((line_x + ox, cur_y + oy), text_line, font=font, fill=fill_rgba,
                          stroke_width=stroke_w, stroke_fill=stroke_rgba)
            else:
                cx = line_x
                for ch, cw, ch_h, cox, coy in chars:
                    draw.text((cx + cox, cur_y + (lh - ch_h) // 2 + coy), ch, font=font, fill=fill_rgba,
                              stroke_width=stroke_w, stroke_fill=stroke_rgba)
                    cx += cw + letter_sp
            cur_y += lh + line_sp
    else:
        # Right-to-left column placement for multi-column vertical Chinese slogans
        cur_x = origin_x + content_w
        for cw, ch_total, chars in col_metrics:
            cur_x -= cw
            cy = origin_y
            step_gap = letter_sp if letter_sp != 0 else max(2 * ss, size // 12)
            for ch, char_w, char_h, cox, coy in chars:
                draw.text((cur_x + (cw - char_w) // 2 + cox, cy + coy), ch, font=font, fill=fill_rgba,
                          stroke_width=stroke_w, stroke_fill=stroke_rgba)
                cy += char_h + step_gap
            cur_x -= line_sp

    out_size = (max(4, total_w // ss), max(4, total_h // ss))
    return canvas.resize(out_size, Image.Resampling.LANCZOS)


def render_text_layer(text_spec: dict[str, Any]) -> Image.Image:
    normalized = normalize_text_spec(text_spec)
    key = json.dumps(normalized, sort_keys=True, ensure_ascii=False)
    return _render_text_cached(key)


@lru_cache(maxsize=128)
def _render_shape_cached(spec_json: str) -> Image.Image:
    spec = json.loads(spec_json)
    ss = 2
    w = int(spec["canvas_size"][0]) * ss
    h = int(spec["canvas_size"][1]) * ss
    shape = spec["shape"]
    fill = parse_hex_color(spec["fill"])
    fill_end = parse_hex_color(spec["fill_end"]) if spec.get("fill_end") else None
    stroke = parse_hex_color(spec["stroke"])
    stroke_w = int(spec["stroke_width"]) * ss
    radius = int(spec["corner_radius"]) * ss

    canvas = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)

    if shape == "stripe":
        if fill_end is not None:
            grad = _linear_gradient_rgba(w, h, fill, fill_end, vertical=False)
            mask = _rounded_mask(w, h, radius) if radius > 0 else Image.new("L", (w, h), 255)
            canvas.paste(grad, (0, 0), mask)
        else:
            if radius > 0:
                draw.rounded_rectangle((0, 0, w - 1, h - 1), radius=radius, fill=fill)
            else:
                draw.rectangle((0, 0, w - 1, h - 1), fill=fill)
        if stroke_w > 0 and stroke[3] > 0:
            inset = stroke_w // 2
            draw.rounded_rectangle((inset, inset, w - 1 - inset, h - 1 - inset),
                                   radius=max(0, radius - inset), outline=stroke, width=stroke_w)

    elif shape == "hazard":
        # Vectorized anti-aliased diagonal warning stripes
        pitch = max(8 * ss, int(spec["stripe_pitch"]) * ss)
        ratio = float(spec["stripe_ratio"])
        theta = math.radians(float(spec["stripe_angle"]))
        yy, xx = np.indices((h, w), dtype=np.float32)
        proj = xx * math.cos(theta) + yy * math.sin(theta)
        phase = (proj % pitch) / pitch
        arr = np.zeros((h, w, 4), dtype=np.uint8)
        primary = phase < ratio
        arr[primary] = fill
        if fill_end is not None:
            arr[~primary] = fill_end
        hazard_img = Image.fromarray(arr, "RGBA")
        if radius > 0:
            canvas.paste(hazard_img, (0, 0), _rounded_mask(w, h, radius))
        else:
            canvas = hazard_img
        if stroke_w > 0 and stroke[3] > 0:
            inset = stroke_w // 2
            ImageDraw.Draw(canvas).rounded_rectangle(
                (inset, inset, w - 1 - inset, h - 1 - inset),
                radius=max(0, radius - inset), outline=stroke, width=stroke_w
            )

    elif shape == "double_line":
        gap = int(spec["secondary_gap"]) * ss
        sec_ratio = max(0.08, min(0.8, float(spec["secondary_ratio"])))
        usable_h = max(4, h - gap)
        sec_h = max(2, round(usable_h * sec_ratio))
        main_h = max(2, usable_h - sec_h)
        draw.rectangle((0, 0, w - 1, main_h - 1), fill=fill)
        sec_color = fill_end if fill_end is not None else fill
        draw.rectangle((0, main_h + gap, w - 1, min(h - 1, main_h + gap + sec_h - 1)), fill=sec_color)

    elif shape == "frame":
        bw = max(4 * ss, stroke_w if stroke_w > 0 else min(w, h) // 10)
        if fill[3] > 0 and fill_end is not None:
            grad = _linear_gradient_rgba(w, h, fill, fill_end, vertical=True)
            canvas.paste(grad, (0, 0), _rounded_mask(w, h, radius))
        elif stroke_w > 0 and fill[3] > 0:
            draw.rounded_rectangle((0, 0, w - 1, h - 1), radius=radius, fill=fill)
        frame_col = stroke if (stroke_w > 0 and stroke[3] > 0) else fill
        inset = bw // 2
        draw.rounded_rectangle((inset, inset, w - 1 - inset, h - 1 - inset),
                               radius=max(0, radius - inset), outline=frame_col, width=bw)

    elif shape == "circle":
        bw = stroke_w
        if fill[3] > 0:
            draw.ellipse((bw, bw, w - 1 - bw, h - 1 - bw), fill=fill)
        if bw > 0 and stroke[3] > 0:
            inset = bw // 2
            draw.ellipse((inset, inset, w - 1 - inset, h - 1 - inset), outline=stroke, width=bw)

    elif shape == "chevron":
        # Tactical V-chevron / angle marking
        pad = max(stroke_w, min(w, h) // 16)
        thick = max(min(w, h) // 4, int(min(w, h) * max(0.12, min(0.48, float(spec["secondary_ratio"])))))
        mid_x = w * 0.5
        pts = [
            (pad, h - pad),
            (mid_x, pad),
            (w - pad, h - pad),
            (w - pad - thick * 0.85, h - pad),
            (mid_x, pad + thick),
            (pad + thick * 0.85, h - pad),
        ]
        if fill_end is not None:
            grad = _linear_gradient_rgba(w, h, fill, fill_end, vertical=True)
            mask = Image.new("L", (w, h), 0)
            ImageDraw.Draw(mask).polygon(pts, fill=255)
            canvas.paste(grad, (0, 0), mask)
        else:
            draw.polygon(pts, fill=fill)
        if stroke_w > 0 and stroke[3] > 0:
            draw.polygon(pts, outline=stroke, width=stroke_w)

    elif shape == "star":
        # Classic 5-pointed insignia star
        cx, cy = w * 0.5, h * 0.52
        outer_r = min(w, h) * 0.45 - stroke_w * 0.5
        inner_r = outer_r * 0.382
        pts = []
        for idx in range(10):
            ang = math.radians(-90 + idx * 36)
            r = outer_r if idx % 2 == 0 else inner_r
            pts.append((cx + r * math.cos(ang), cy + r * math.sin(ang)))
        if fill_end is not None:
            grad = _linear_gradient_rgba(w, h, fill, fill_end, vertical=True)
            mask = Image.new("L", (w, h), 0)
            ImageDraw.Draw(mask).polygon(pts, fill=255)
            canvas.paste(grad, (0, 0), mask)
        else:
            draw.polygon(pts, fill=fill)
        if stroke_w > 0 and stroke[3] > 0:
            draw.polygon(pts, outline=stroke, width=stroke_w)

    elif shape == "roundel":
        # Classic concentric aviation/vehicle roundel
        pad = max(stroke_w // 2, 2)
        d = min(w, h) - pad * 2
        x0, y0 = (w - d) * 0.5, (h - d) * 0.5
        inner_col = fill_end if fill_end is not None else (244, 244, 242, 255)
        draw.ellipse((x0, y0, x0 + d, y0 + d), fill=fill)
        m1 = d * 0.17
        draw.ellipse((x0 + m1, y0 + m1, x0 + d - m1, y0 + d - m1), fill=inner_col)
        m2 = d * 0.33
        draw.ellipse((x0 + m2, y0 + m2, x0 + d - m2, y0 + d - m2), fill=fill)
        if stroke_w > 0 and stroke[3] > 0:
            draw.ellipse((x0, y0, x0 + d, y0 + d), outline=stroke, width=stroke_w)

    out_size = (max(4, w // ss), max(4, h // ss))
    return canvas.resize(out_size, Image.Resampling.LANCZOS)


def render_shape_layer(shape_spec: dict[str, Any]) -> Image.Image:
    normalized = normalize_shape_spec(shape_spec)
    key = json.dumps(normalized, sort_keys=True, ensure_ascii=False)
    return _render_shape_cached(key)


def parametric_digest(kind: str, spec: dict[str, Any]) -> str:
    norm = normalize_text_spec(spec) if kind == "text" else normalize_shape_spec(spec)
    raw = f"{kind}:{json.dumps(norm, sort_keys=True, ensure_ascii=False)}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


def list_builtin_elements() -> list[dict[str, Any]]:
    """Scan assets/elements/ and categorize built-in decals, borders, tiles, and theme packs for the Asset Bin."""
    elements_dir = ROOT / "assets/elements"
    if not elements_dir.is_dir():
        return []
    items: list[dict[str, Any]] = []
    for path in sorted(elements_dir.rglob("*.png")):
        if "总览" in path.stem:
            continue
        rel = path.relative_to(ROOT).as_posix()
        stem = path.stem
        parent_name = path.parent.name
        if parent_name == "sui":
            category = "终末地·祀主题"
        elif parent_name != "elements":
            category = parent_name
        elif stem.startswith("徽记"):
            category = "徽记"
        elif stem.startswith("边条"):
            category = "边条"
        elif stem.startswith("角饰"):
            category = "角饰"
        elif stem.startswith("底纹"):
            category = "底纹"
        elif stem.startswith("文字"):
            category = "文字预设"
        elif stem.startswith("标签"):
            category = "警示与封条"
        else:
            category = "其他装饰"
        is_tile = stem.startswith("底纹")
        try:
            with Image.open(path) as img:
                w, h = img.size
        except OSError:
            continue
        items.append({
            "id": f"builtin:{rel}",
            "name": stem,
            "category": category,
            "path": rel,
            "is_tile": is_tile,
            "width": w,
            "height": h,
        })
    return items
