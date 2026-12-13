"""Read the top level of a 2D DDS and write 8-bit RGBA or DXT5 textures."""
from __future__ import annotations

from contextlib import contextmanager, nullcontext
from pathlib import Path
import struct
from typing import BinaryIO

from PIL import Image

from studio_preferences import tr


def _check_size(width: int, height: int) -> None:
    if not (0 < width <= 8192 and 0 < height <= 8192):
        raise ValueError(tr("DDS 的宽和高须在 1 至 8192 像素之间。", "DDS dimensions must be between 1 and 8192 pixels."))


def _decode_dds(stream: BinaryIO, header_only: bool) -> Image.Image | tuple[int, int]:
    header = stream.read(128)
    if (len(header) != 128 or header[:4] != b"DDS " or struct.unpack_from("<I", header, 4)[0] != 124
            or struct.unpack_from("<I", header, 76)[0] != 32):
        raise ValueError(tr("DDS 文件头无效或不完整。", "Invalid or incomplete DDS header."))
    height, width, pitch, depth = struct.unpack_from("<4I", header, 12)
    _check_size(width, height)
    caps2 = struct.unpack_from("<I", header, 112)[0]
    multi = depth > 1 or caps2 & (0x200 | 0x200000)  # DDSCAPS2_CUBEMAP / VOLUME
    dx10 = header[84:88] == b"DX10"
    dxgi = None
    if dx10:
        dxgi, dimension, flags, count, _ = struct.unpack("<5I", stream.read(20))
        multi = multi or dimension != 3 or flags & 4 or count > 1
    if multi:
        raise ValueError(tr("仅支持单张二维 DDS，不支持立方体、体积纹理或纹理数组。",
                            "Only single 2D DDS textures are supported. Cube maps, volumes and arrays are unsupported."))

    # sRGB BC1/2/3 use the same blocks as their UNORM variants. Keep encoded colors.
    bc = {72: 1, 75: 2, 78: 3}.get(dxgi)
    layout = {87: "BGRA", 90: "BGRA", 91: "BGRA", 88: "BGRX", 92: "BGRX", 93: "BGRX"}.get(dxgi)
    # Bypass Pillow's per-pixel Python mask decoder for legacy RGBA8.
    flags, fourcc, bits, red, green, blue, alpha = struct.unpack_from("<7I", header, 80)
    if (flags, fourcc, bits, green, alpha) == (0x41, 0, 32, 0xFF00, 0xFF000000):
        layout = {(0xFF0000, 0xFF): "BGRA", (0xFF, 0xFF0000): "RGBA"}.get((red, blue))

    has_pitch = struct.unpack_from("<I", header, 8)[0] & 0x8  # DDSD_PITCH
    stride = pitch if has_pitch and pitch else width * 4
    if layout and (stride < width * 4 or stride * height > 512 * 1024**2):
        raise OSError("Invalid DDS row pitch")
    if not (bc or layout):
        stream.seek(0)
        image = Image.open(stream, formats=("DDS",))
        if not header_only:
            image.load()
            return image
        with image:
            codec = getattr(image, "pixel_format", None)
    else:
        codec = f"BC{bc}" if bc else None

    if codec:
        block = 8 if codec in ("DXT1", "BC1", "BC4") else 16
        size = ((width + 3) // 4) * ((height + 3) // 4) * block
    else:
        size = height * (stride if layout else width * (4 if dx10 else bits // 8))
    if header_only:
        # Reject truncated library entries without decoding an entire directory.
        if stream.seek(0, 2) < (148 if dx10 else 128) + size:
            raise OSError("Incomplete DDS pixels")
        return width, height

    pixels = stream.read(size)
    if len(pixels) != size:
        raise OSError("Incomplete DDS pixels")
    if bc:
        image = Image.frombytes("RGBA", (width, height), pixels, "bcn", (bc, codec))
    else:
        mode = "RGB" if layout == "BGRX" else "RGBA"
        image = Image.frombytes(mode, (width, height), pixels, "raw", layout, stride, 1)
    image.format = "DDS"
    return image


def _read_dds(stream: BinaryIO, *, header_only: bool = False):
    try:
        return _decode_dds(stream, header_only)
    except (OSError, NotImplementedError, struct.error, SyntaxError) as exc:
        raise ValueError(tr("DDS 贴图损坏或编码不受支持。", "Corrupt or unsupported DDS texture.")) from exc


def texture_size(path: Path) -> tuple[int, int]:
    if path.suffix.lower() == ".dds":
        with path.open("rb") as stream:
            return _read_dds(stream, header_only=True)
    with Image.open(path) as image:
        return image.size


@contextmanager
def open_texture(source: Path | BinaryIO, *, dds: bool = False):
    """Keep file and ZIP streams open through decoding."""
    if isinstance(source, Path):
        dds = source.suffix.lower() == ".dds"
    if not dds:
        with Image.open(source) as image:
            yield image
        return
    with source.open("rb") if isinstance(source, Path) else nullcontext(source) as stream:
        with _read_dds(stream) as image:
            yield image


def save_dds(image: Image.Image, path: Path, *, dxt5: bool = False) -> None:
    _check_size(*image.size)
    rgba = image if image.mode == "RGBA" else image.convert("RGBA")
    if not dxt5:
        rgba.save(path, format="DDS")
        return
    with path.open("wb") as stream:
        rgba.save(stream, format="DDS", pixel_format="DXT5")
        # DDSD_LINEARSIZE is the whole top level, not the size of one row.
        size = ((rgba.width + 3) // 4) * ((rgba.height + 3) // 4) * 16
        if stream.tell() != 128 + size:
            raise ValueError(tr("DDS 压缩数据长度不正确。", "Incorrect DXT5 payload length."))
        stream.seek(20)
        stream.write(struct.pack("<I", size))
