"""AI livery art / itasha illustration generation and offline local asset refinement (cutout, sticker border, color harmony)."""
from __future__ import annotations

import base64
import ctypes
import io
import json
import os
import tempfile
import threading
from collections import deque
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

import numpy as np
from PIL import Image, ImageFilter

from project_v3 import parse_hex_color
from studio_preferences import settings_path

_IMAGE_DEFAULTS = {
    "protocol": "openai_images",  # "openai_images" | "sd_webui"
    "base_url": "",
    "model": "gpt-image-1",
}
_IMAGE_LOCK = threading.Lock()

ART_STYLE_PRESETS: list[dict[str, str]] = [
    {
        "id": "itasha_character",
        "label": "二次元痛车立绘",
        "label_en": "Anime itasha character",
        "hint": "清透赛璐璐动漫半身/侧身立绘，纯白背景便于自动抠图",
        "hint_en": "Vibrant cel-shaded anime character art on pure white background for clean cutout",
        "prompt_prefix": (
            "Anime itasha vehicle decal illustration, high-detail cel-shaded character half-body dynamic pose, "
            "crisp clean lineart, vibrant saturated colors, isolated centered composition with complete margins, "
            "pure solid flat #FFFFFF white background, no scenery, no text, no watermark, "
        ),
        "default_size": "1024x1024",
    },
    {
        "id": "chibi_sticker",
        "label": "Q版萌系贴纸",
        "label_en": "Chibi vinyl sticker",
        "hint": "可爱 Q 版角色贴纸，粗描边高辨识度，贴炮塔/机身超显眼",
        "hint_en": "Cute chibi mascot decal with bold clean outlines, high readability on armor",
        "prompt_prefix": (
            "Cute anime chibi character vinyl sticker design, expressive cheerful pose, bold clean dark outlines, "
            "smooth cel shading, thick crisp white die-cut sticker border, isolated centered on pure solid #FFFFFF white background, "
            "no shadows, no background elements, no text, "
        ),
        "default_size": "1024x1024",
    },
    {
        "id": "cyber_emblem",
        "label": "赛博机甲队徽",
        "label_en": "Sci-fi mecha emblem",
        "hint": "硬核科幻几何徽记与战术标志，适合现代/科幻风格涂装",
        "hint_en": "Sharp futuristic geometric squadron crest, high-contrast vector style",
        "prompt_prefix": (
            "Futuristic mecha squadron emblem logo, sharp geometric vector graphic style, sleek high-contrast metallic and neon accents, "
            "clean symmetric badge composition, isolated centered on pure solid #FFFFFF white background, no mockup, no text, "
        ),
        "default_size": "1024x1024",
    },
    {
        "id": "military_badge",
        "label": "战术军事臂章",
        "label_en": "Tactical military insignia",
        "hint": "经典航空/装甲部队盾徽与动物图腾，硬朗写实风格",
        "hint_en": "Classic armored/aviation squadron crest and heraldic animal mascot",
        "prompt_prefix": (
            "Military aviation and tank squadron insignia decal, crisp bold heraldic badge graphic, clean flat vector shading, "
            "high contrast colors, isolated centered on pure solid #FFFFFF white background, no fabric texture, no text, "
        ),
        "default_size": "1024x1024",
    },
    {
        "id": "ink_motif",
        "label": "国风墨绘纹饰",
        "label_en": "East Asian ink motif",
        "hint": "行云流水、龙凤鹤纹与青金点缀，适合东方主题痛车",
        "hint_en": "Expressive ink wash motif with gold/jade accents for Eastern themes",
        "prompt_prefix": (
            "East Asian ink brush decorative vehicle decal motif, flowing clouds and calligraphy brush strokes with subtle gold accents, "
            "crisp high-contrast graphic illustration, isolated centered on pure solid #FFFFFF white background, no paper texture, "
        ),
        "default_size": "1024x1024",
    },
]


def _settings_file() -> Path:
    return settings_path().with_name("image-settings.json")


def _read_raw() -> dict[str, Any]:
    path = _settings_file()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else _IMAGE_DEFAULTS.copy()
    except (FileNotFoundError, ValueError, OSError):
        return _IMAGE_DEFAULTS.copy()


def _public(data: dict[str, Any]) -> dict[str, Any]:
    return {
        "protocol": data.get("protocol", "openai_images"),
        "base_url": data.get("base_url", ""),
        "model": data.get("model", "gpt-image-1"),
        "has_api_key": bool(data.get("protected_key")),
    }


def get_image_settings() -> dict[str, Any]:
    return _public(_read_raw())


def _dpapi(data: bytes, *, encrypt: bool) -> bytes:
    if os.name != "nt":
        raise ValueError("此版本使用 Windows 用户凭据保护保存密钥。")

    class Blob(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint32), ("data", ctypes.c_void_p)]

    buffer = ctypes.create_string_buffer(data)
    src = Blob(len(data), ctypes.cast(buffer, ctypes.c_void_p))
    out = Blob()
    crypt = ctypes.windll.crypt32
    transform = crypt.CryptProtectData if encrypt else crypt.CryptUnprotectData
    if not transform(ctypes.byref(src), None, None, None, None, 1, ctypes.byref(out)):
        raise ValueError("无法使用当前 Windows 用户保护或解锁图像模型密钥，请重新输入。")
    try:
        return ctypes.string_at(out.data, out.size)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(out.data))


def _resolve_endpoint(protocol: str, base_url: str) -> str:
    if protocol not in ("openai_images", "sd_webui"):
        raise ValueError("不支持的图像生成接口协议。")
    if not isinstance(base_url, str) or not base_url.strip() or len(base_url) > 2048:
        raise ValueError("请填写完整的图像生成接口地址（HTTP/HTTPS）。")
    clean = base_url.strip().rstrip("/")
    parsed = urlsplit(clean)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("图像接口地址须为有效的 HTTP(S) 地址，密钥请填入 API Key 栏。")
    if protocol == "sd_webui":
        if parsed.path.endswith("/sdapi/v1/txt2img"):
            return clean
        return clean + "/sdapi/v1/txt2img"
    if parsed.path.endswith("/images/generations"):
        return clean
    if not parsed.path:
        return clean + "/v1/images/generations"
    return clean + "/images/generations"


def _resolve_settings(payload: dict[str, Any], saved: dict[str, Any]) -> tuple[dict[str, Any], str]:
    protocol = str(payload.get("protocol", saved.get("protocol", "openai_images")))
    base_url = str(payload.get("base_url", saved.get("base_url", ""))).strip().rstrip("/")
    model = str(payload.get("model", saved.get("model", "gpt-image-1"))).strip()
    if protocol == "openai_images" and not model:
        raise ValueError("请填写图像生成模型 ID（如 gpt-image-1、dall-e-3 或 black-forest-labs/FLUX.1-schnell）。")
    _resolve_endpoint(protocol, base_url)
    key = payload.get("api_key", "")
    if not isinstance(key, str) or len(key) > 8192:
        raise ValueError("API Key 格式无效。")
    if payload.get("clear_api_key") is True:
        key = ""
    elif "api_key" not in payload and saved.get("protected_key") and base_url == saved.get("base_url"):
        try:
            key = _dpapi(base64.b64decode(saved["protected_key"], validate=True), encrypt=False).decode("utf-8")
        except (ValueError, TypeError):
            raise ValueError("无法解锁已存图像模型密钥，请重新输入。") from None
    return {"protocol": protocol, "base_url": base_url, "model": model}, key


def save_image_settings(payload: dict[str, Any]) -> dict[str, Any]:
    with _IMAGE_LOCK:
        settings, key = _resolve_settings(payload, _read_raw())
        if key:
            settings["protected_key"] = base64.b64encode(_dpapi(key.encode(), encrypt=True)).decode("ascii")
        path = _settings_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
            tmp = Path(out.name)
        try:
            tmp.write_text(json.dumps(settings, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)
        return _public(settings)


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def generate_livery_art(
    prompt: str,
    *,
    style_id: str = "itasha_character",
    size: str = "1024x1024",
    auto_cutout: bool = True,
    outline_width: int = 0,
    outline_color: str = "#FFFFFF",
) -> tuple[Image.Image, list[str]]:
    """Generate livery art via configured OpenAI-compatible or local SD WebUI endpoint, with optional cutout."""
    clean_prompt = (prompt or "").strip()
    if not clean_prompt or len(clean_prompt) > 2000:
        raise ValueError("请输入 1–2000 字符的画面描述（例如：银发双马尾机甲少女，薄荷绿与白金配色）。")

    settings, key = _resolve_settings({}, _read_raw())
    preset = next((p for p in ART_STYLE_PRESETS if p["id"] == style_id), None)
    full_prompt = (preset["prompt_prefix"] if preset else "") + clean_prompt

    url = _resolve_endpoint(settings["protocol"], settings["base_url"])
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"

    if settings["protocol"] == "sd_webui":
        parts = size.lower().split("x")
        w = int(parts[0]) if len(parts) == 2 and parts[0].isdigit() else 1024
        h = int(parts[1]) if len(parts) == 2 and parts[1].isdigit() else 1024
        payload = {
            "prompt": full_prompt,
            "negative_prompt": "blurry, lowres, watermark, text, signature, complex background, photo frame, cropped",
            "width": max(256, min(1536, w)),
            "height": max(256, min(1536, h)),
            "steps": 24,
            "cfg_scale": 7.0,
        }
    else:
        payload = {
            "model": settings["model"],
            "prompt": full_prompt,
            "n": 1,
            "size": size if size in ("1024x1024", "1024x1536", "1536x1024", "1024x768", "768x1024") else "1024x1024",
            "response_format": "b64_json",
        }

    req = Request(url, json.dumps(payload).encode("utf-8"), headers)
    try:
        with build_opener(_NoRedirect()).open(req, timeout=120) as resp:
            raw = resp.read(25_000_001)
    except HTTPError as exc:
        detail = ""
        try:
            detail = exc.read(512).decode("utf-8", errors="ignore")
        except Exception:
            pass
        exc.close()
        # Some OpenAI-compatible image providers reject response_format; retry once without it on 400.
        if exc.code == 400 and settings["protocol"] == "openai_images" and "response_format" in payload:
            payload.pop("response_format", None)
            req2 = Request(url, json.dumps(payload).encode("utf-8"), headers)
            try:
                with build_opener(_NoRedirect()).open(req2, timeout=120) as resp2:
                    raw = resp2.read(25_000_001)
            except Exception as err2:
                raise ValueError(f"图像接口返回 HTTP {exc.code}，请检查模型 ID、尺寸或余额。") from err2
        else:
            raise ValueError(f"图像接口返回 HTTP {exc.code}，请检查地址、密钥或模型 ID。{detail[:140]}") from None
    except (URLError, OSError, ValueError) as exc:
        raise ValueError(f"无法连接图像生成服务：{exc}") from None

    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise ValueError("图像接口未返回有效 JSON。") from exc

    img_bytes: bytes | None = None
    if settings["protocol"] == "sd_webui":
        imgs = data.get("images") or []
        if imgs:
            img_bytes = base64.b64decode(imgs[0].split(",", 1)[-1])
    else:
        items = data.get("data") or []
        if items and isinstance(items[0], dict):
            if items[0].get("b64_json"):
                img_bytes = base64.b64decode(items[0]["b64_json"])
            elif items[0].get("url"):
                img_url = str(items[0]["url"])
                parsed_img = urlsplit(img_url)
                if parsed_img.scheme not in ("http", "https"):
                    raise ValueError("图像接口返回了无效的图片链接。")
                with build_opener().open(Request(img_url, headers={"User-Agent": "LiveryStudio/1.0"}), timeout=60) as r:
                    img_bytes = r.read(25_000_001)

    if not img_bytes:
        raise ValueError("图像接口未返回图片数据，请检查模型配置。")

    img = Image.open(io.BytesIO(img_bytes)).convert("RGBA")
    refined, palette = refine_asset_image(
        img,
        remove_bg=auto_cutout,
        bg_tolerance=30,
        bg_feather=1.2,
        bg_mode="auto",
        auto_trim=auto_cutout,
        outline_width=outline_width,
        outline_color=outline_color,
    )
    return refined, palette


# ---------------------------------------------------------------------------
# Offline Local Aesthetic & Cutout Refinement Engine (NumPy + Pillow, zero API)
# ---------------------------------------------------------------------------

def _detect_border_color(rgb: np.ndarray, alpha: np.ndarray) -> np.ndarray:
    """Sample opaque pixels along the image border and return their median RGB."""
    top = rgb[0, alpha[0] > 128]
    bot = rgb[-1, alpha[-1] > 128]
    left = rgb[:, 0][alpha[:, 0] > 128]
    right = rgb[:, -1][alpha[:, -1] > 128]
    samples = [arr for arr in (top, bot, left, right) if len(arr)]
    if not samples:
        return np.array([255.0, 255.0, 255.0], dtype=np.float32)
    border = np.concatenate(samples, axis=0)
    return np.median(border, axis=0).astype(np.float32)


def remove_background_flood(
    img: Image.Image,
    *,
    tolerance: float = 28.0,
    feather: float = 1.2,
    bg_mode: str = "auto",
    custom_color: str | None = None,
) -> Image.Image:
    """Remove exterior solid/near-solid background via border-connected flood fill while preserving interior highlights."""
    rgba = img.convert("RGBA")
    arr = np.asarray(rgba, dtype=np.uint8).copy()
    h, w, _ = arr.shape
    if h < 4 or w < 4:
        return rgba

    rgb = arr[:, :, :3].astype(np.float32)
    alpha = arr[:, :, 3]

    if bg_mode == "white":
        ref = np.array([255.0, 255.0, 255.0], dtype=np.float32)
    elif bg_mode == "black":
        ref = np.array([0.0, 0.0, 0.0], dtype=np.float32)
    elif bg_mode == "custom" and custom_color:
        r, g, b, _ = parse_hex_color(custom_color)
        ref = np.array([float(r), float(g), float(b)], dtype=np.float32)
    else:
        ref = _detect_border_color(rgb, alpha)

    # Color distance in RGB space (max Euclidean ~441; scale tolerance [0..100] cleanly)
    tol_px = max(4.0, float(tolerance) * 2.55)
    dist = np.linalg.norm(rgb - ref[None, None, :], axis=2)
    candidate = (dist <= tol_px) | (alpha < 16)

    # Border-seeded BFS flood fill so white eyes/shirts inside a character stay opaque!
    visited = np.zeros((h, w), dtype=bool)
    q: deque[tuple[int, int]] = deque()
    for x in range(w):
        if candidate[0, x]:
            visited[0, x] = True
            q.append((0, x))
        if candidate[h - 1, x] and not visited[h - 1, x]:
            visited[h - 1, x] = True
            q.append((h - 1, x))
    for y in range(1, h - 1):
        if candidate[y, 0] and not visited[y, 0]:
            visited[y, 0] = True
            q.append((y, 0))
        if candidate[y, w - 1] and not visited[y, w - 1]:
            visited[y, w - 1] = True
            q.append((y, w - 1))

    while q:
        cy, cx = q.popleft()
        if cy > 0 and not visited[cy - 1, cx] and candidate[cy - 1, cx]:
            visited[cy - 1, cx] = True
            q.append((cy - 1, cx))
        if cy + 1 < h and not visited[cy + 1, cx] and candidate[cy + 1, cx]:
            visited[cy + 1, cx] = True
            q.append((cy + 1, cx))
        if cx > 0 and not visited[cy, cx - 1] and candidate[cy, cx - 1]:
            visited[cy, cx - 1] = True
            q.append((cy, cx - 1))
        if cx + 1 < w and not visited[cy, cx + 1] and candidate[cy, cx + 1]:
            visited[cy, cx + 1] = True
            q.append((cy, cx + 1))

    new_alpha = alpha.astype(np.float32)
    new_alpha[visited] = 0.0

    # Soft anti-aliased fringe cleanup on 1-2px transition ring adjacent to removed background
    if feather > 0.05:
        bg_mask_img = Image.fromarray((visited.astype(np.uint8) * 255), "L")
        dilated = np.asarray(bg_mask_img.filter(ImageFilter.MaxFilter(3)), dtype=np.uint8) > 0
        fringe = dilated & (~visited) & (alpha > 0)
        if fringe.any():
            soft_band = np.clip((dist[fringe] - tol_px * 0.72) / max(tol_px * 0.85, 8.0), 0.0, 1.0)
            new_alpha[fringe] = np.minimum(new_alpha[fringe], soft_band * 255.0)
        if feather >= 0.6:
            a_img = Image.fromarray(np.rint(new_alpha).clip(0, 255).astype(np.uint8), "L")
            blurred_a = np.asarray(a_img.filter(ImageFilter.GaussianBlur(radius=min(3.0, feather * 0.65))), dtype=np.float32)
            # Only soften along the boundary band so opaque interiors stay razor sharp
            edge_band = np.asarray(bg_mask_img.filter(ImageFilter.MaxFilter(5)), dtype=np.uint8) > 0
            new_alpha[edge_band] = np.minimum(new_alpha[edge_band], blurred_a[edge_band])

    arr[:, :, 3] = np.rint(new_alpha).clip(0, 255).astype(np.uint8)
    return Image.fromarray(arr, "RGBA")


def auto_trim_alpha(img: Image.Image, padding: int = 4) -> Image.Image:
    """Crop empty transparent margins around the subject."""
    rgba = img.convert("RGBA")
    alpha = rgba.getchannel("A")
    bbox = alpha.point(lambda v: 255 if v > 8 else 0).getbbox()
    if not bbox:
        return rgba
    x0 = max(0, bbox[0] - padding)
    y0 = max(0, bbox[1] - padding)
    x1 = min(rgba.width, bbox[2] + padding)
    y1 = min(rgba.height, bbox[3] + padding)
    return rgba.crop((x0, y0, x1, y1))


def add_sticker_outline(img: Image.Image, width: int = 8, color: str = "#FFFFFF") -> Image.Image:
    """Add a smooth vinyl sticker border around opaque silhouette (classic itasha decal finish)."""
    width = max(0, min(64, int(width)))
    if width <= 0:
        return img.convert("RGBA")
    rgba = img.convert("RGBA")
    pad = width + 4
    canvas = Image.new("RGBA", (rgba.width + pad * 2, rgba.height + pad * 2), (0, 0, 0, 0))
    canvas.paste(rgba, (pad, pad))

    alpha = canvas.getchannel("A")
    # Build smooth rounded dilation by stacking circular MaxFilter/Gaussian passes
    dilated = alpha
    rem = width
    while rem > 0:
        step = min(rem, 4)
        ksize = step * 2 + 1
        dilated = dilated.filter(ImageFilter.MaxFilter(ksize))
        rem -= step
    dilated = dilated.filter(ImageFilter.GaussianBlur(radius=max(0.8, width * 0.14)))
    # Crisp up outer sticker contour while keeping antialiasing
    d_arr = np.asarray(dilated, dtype=np.float32)
    d_arr = np.clip((d_arr - 95.0) * 3.8, 0.0, 255.0).astype(np.uint8)
    border_mask = Image.fromarray(d_arr, "L")

    r, g, b, a = parse_hex_color(color)
    border_layer = Image.new("RGBA", canvas.size, (r, g, b, 255))
    if a < 255:
        border_mask = border_mask.point(lambda v: int(v * a / 255))
    border_layer.putalpha(border_mask)
    return Image.alpha_composite(border_layer, canvas)


def extract_harmony_palette(img: Image.Image, count: int = 5) -> list[str]:
    """Extract harmonious theme hex colors (dominant + vibrant accents) from opaque subject pixels."""
    rgba = img.convert("RGBA")
    thumb = rgba.copy()
    thumb.thumbnail((160, 160), Image.Resampling.BILINEAR)
    arr = np.asarray(thumb, dtype=np.uint8)
    opaque = arr[arr[:, :, 3] > 140][:, :3]
    if len(opaque) < 12:
        return ["#2E3E3B", "#A4DFCF", "#F2B830", "#E85D4A", "#F4F4F2"]

    # Quantize to 12 colors first via Pillow median cut, then rank by coverage + saturation diversity
    sample_img = Image.fromarray(opaque.reshape((-1, 1, 3)), "RGB")
    quant = sample_img.quantize(colors=min(12, max(count, 6)), method=Image.Quantize.MEDIANCUT)
    pal_raw = quant.getpalette() or []
    counts = quant.histogram()
    candidates: list[tuple[float, tuple[int, int, int]]] = []
    total = max(1, len(opaque))
    for idx, cnt in enumerate(counts):
        if cnt <= 0 or idx * 3 + 2 >= len(pal_raw):
            continue
        r, g, b = pal_raw[idx * 3], pal_raw[idx * 3 + 1], pal_raw[idx * 3 + 2]
        cmax, cmin = max(r, g, b) / 255.0, min(r, g, b) / 255.0
        sat = (cmax - cmin) / max(cmax, 1e-4)
        lum = (0.299 * r + 0.587 * g + 0.114 * b) / 255.0
        # Slight preference for usable mid-tone / vibrant theme colors over pure black/white noise
        weight = (cnt / total) * (0.65 + 0.85 * sat) * (0.45 if (lum > 0.94 or lum < 0.07) else 1.0)
        candidates.append((weight, (r, g, b)))

    candidates.sort(key=lambda item: -item[0])
    chosen: list[tuple[int, int, int]] = []
    for _, rgb in candidates:
        if all(
            ((rgb[0] - c[0]) ** 2 + (rgb[1] - c[1]) ** 2 + (rgb[2] - c[2]) ** 2) ** 0.5 >= 38
            for c in chosen
        ):
            chosen.append(rgb)
        if len(chosen) >= count:
            break
    if not chosen:
        chosen = [(46, 62, 59), (164, 223, 207), (242, 184, 48)]
    return [f"#{r:02X}{g:02X}{b:02X}" for r, g, b in chosen]


def refine_asset_image(
    img: Image.Image,
    *,
    alpha_mode: str = "keep",
    remove_bg: bool = False,
    bg_tolerance: float = 28.0,
    bg_feather: float = 1.2,
    bg_mode: str = "auto",
    bg_color: str | None = None,
    auto_trim: bool = False,
    outline_width: int = 0,
    outline_color: str = "#FFFFFF",
) -> tuple[Image.Image, list[str]]:
    """Run local refinement pipeline (cutout -> trim -> sticker outline) and return (image, harmony_palette)."""
    out = img.convert("RGBA")
    if alpha_mode == "opaque":
        out.putalpha(255)
    elif alpha_mode == "invert":
        out.putalpha(out.getchannel("A").point(lambda a: 255 - a))
    elif alpha_mode != "keep":
        raise ValueError("Invalid alpha mode")
    if remove_bg:
        out = remove_background_flood(
            out,
            tolerance=bg_tolerance,
            feather=bg_feather,
            bg_mode=bg_mode,
            custom_color=bg_color,
        )
    if auto_trim:
        out = auto_trim_alpha(out, padding=4)
    if outline_width > 0:
        out = add_sticker_outline(out, width=outline_width, color=outline_color)
    palette = extract_harmony_palette(out, count=5)
    return out, palette
