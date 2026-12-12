"""Generate the PLZ-05 decal element set: emblems, borders, tags, text, backgrounds.

    python tools/make_elements.py            # write assets/elements/*.png
    python tools/make_elements.py text "青龙" --font FZSTK --size 220 --fill "#F0DFA8"
"""
import argparse
import math
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "assets/elements"
SS = 4  # supersample factor for the drawn line art

BLACK = "#0E1410"
BLACK_RGBA = (14, 20, 16, 215)
JADE = "#2E5A46"
PALE = "#6FA98C"
GOLD = "#C9A227"
BRIGHT = "#F0DFA8"
MOON = "#E8E4DA"
RED = "#B23A48"
RED_RGBA = (178, 58, 72, 220)
TEAL = "#2E7A8C"
DEEP_TEAL = "#1B4F5A"
MINT = "#B9D6B4"
INK = "#14181A"
SUI = ROOT / "assets/elements/sui"

FONTS = {
    "FZSTK": "C:/Windows/Fonts/FZSTK.TTF",
    "FZYTK": "C:/Windows/Fonts/FZYTK.TTF",
    "simhei": "C:/Windows/Fonts/simhei.ttf",
    "simkai": "C:/Windows/Fonts/simkai.ttf",
    "STKAITI": "C:/Windows/Fonts/STKAITI.TTF",
    "STXINGKA": "C:/Windows/Fonts/STXINGKA.TTF",
    "msyh": "C:/Windows/Fonts/msyh.ttc",
    "impact": "C:/Windows/Fonts/impact.ttf",
    "arialn": "C:/Windows/Fonts/ARIALN.TTF",
    "arialbd": "C:/Windows/Fonts/arialbd.ttf",
}


def canvas(size):
    if isinstance(size, tuple):
        return Image.new("RGBA", size, (0, 0, 0, 0))
    return Image.new("RGBA", (size, size), (0, 0, 0, 0))


def line(draw, points, color, width, closed=False):
    """Polyline with round joints."""
    points = [(round(x), round(y)) for x, y in points]
    if closed:
        points = points + [points[0]]
    draw.line(points, fill=color, width=round(width), joint="curve")
    radius = width / 2
    for x, y in points:
        draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=color)


def arc(draw, box, start, end, color, width):
    draw.arc(box, start, end, fill=color, width=round(width))


def spiral(draw, cx, cy, r0, r1, turns, color, width, angle=0.0):
    """Logarithmic spiral polyline, the shape of a cloud curl."""
    points = []
    steps = 90
    for index in range(steps + 1):
        t = index / steps
        angle_now = angle + turns * 2 * math.pi * t
        radius = r0 * (r1 / r0) ** t
        points.append((cx + radius * math.cos(angle_now), cy + radius * math.sin(angle_now)))
    line(draw, points, color, width)


def leiwen(draw, x, y, size, color, width):
    """One squared-spiral meander unit (回纹)."""
    unit = [(0, 0.78), (0.78, 0.78), (0.78, 0.24), (0.26, 0.24),
            (0.26, 0.52), (0.52, 0.52)]
    line(draw, [(x + px * size, y + py * size) for px, py in unit], color, width)


def cloud(draw, x, y, size, color, width):
    """Cloud scroll: a curled spiral with a trailing tail."""
    spiral(draw, x + size * 0.38, y + size * 0.5, size * 0.06, size * 0.3, 1.15,
           color, width, angle=math.pi * 0.4)
    tail = [(x + size * 0.08, y + size * 0.62), (x + size * 0.3, y + size * 0.68),
            (x + size * 0.52, y + size * 0.78)]
    line(draw, tail, color, width)
    arc(draw, (x + size * 0.1, y + size * 0.1, x + size * 0.62, y + size * 0.55),
        200, 340, color, width)


def scale(draw, x, y, size, color, width):
    """One overlapping scale (鳞)."""
    arc(draw, (x, y - size * 0.5, x + size, y + size * 0.5), 0, 180, color, width)


def draw_tiled(kind, size, color, width, cells):
    """Build one tileable texture, wrapping motifs that cross the edge."""
    big = canvas(size * SS)
    draw = ImageDraw.Draw(big)
    unit = size * SS / cells
    if kind == "回纹":
        for row in range(cells):
            for column in range(cells):
                leiwen(draw, column * unit, row * unit, unit, color, width * SS)
    elif kind == "祥云":
        for row in range(cells):
            for column in range(cells):
                cloud(draw, column * unit, row * unit, unit, color, width * SS)
    elif kind == "鳞片":
        for row in range(cells + 1):
            for column in range(cells + 1):
                offset = unit * 0.5 * (row % 2)
                scale(draw, column * unit - unit * 0.5 + offset, row * unit * 0.5, unit,
                      color, width * SS)
    else:
        raise ValueError(kind)
    return big.resize((size, size), Image.Resampling.LANCZOS)


def gradient(size, top, bottom):
    """Vertical two-colour ramp on transparent ground."""
    strip = Image.new("RGBA", (1, size))
    for y in range(size):
        t = y / max(1, size - 1)
        colour = tuple(round(a + (b - a) * t) for a, b in zip(top, bottom))
        strip.putpixel((0, y), colour + (255,))
    return strip.resize((size, size))


def emblem_circle(size, colour, inner):
    """Round emblem plate with a cloud-scroll ring."""
    big = canvas(size * SS)
    draw = ImageDraw.Draw(big)
    radius = size * SS * 0.46
    centre = size * SS / 2
    draw.ellipse((centre - radius, centre - radius, centre + radius, centre + radius),
                 outline=colour, width=round(size * SS * 0.035))
    ring = radius * 0.82
    for index in range(12):
        angle = index * math.pi / 6
        cx = centre + ring * math.cos(angle)
        cy = centre + ring * math.sin(angle)
        spiral(draw, cx, cy, size * SS * 0.004, size * SS * 0.05, 0.8, colour,
               size * SS * 0.012, angle=angle + math.pi)
    inner_radius = radius * 0.6
    draw.ellipse((centre - inner_radius, centre - inner_radius,
                  centre + inner_radius, centre + inner_radius),
                 outline=colour, width=round(size * SS * 0.02))
    if inner:
        layer = Image.open(ROOT / inner).convert("RGBA")
        factor = radius * 1.05 / max(layer.size)
        new_size = (round(layer.width * factor), round(layer.height * factor))
        layer = layer.resize(new_size, Image.Resampling.LANCZOS)
        spot = (round(centre - layer.width / 2), round(centre - layer.height / 2))
        big.alpha_composite(layer, spot)
    return big.resize((size, size), Image.Resampling.LANCZOS)


def emblem_square(size, colour):
    """Square leiwen plate."""
    big = canvas(size * SS)
    draw = ImageDraw.Draw(big)
    step = size * SS
    for row in range(4):
        for column in range(4):
            leiwen(draw, column * step / 4, row * step / 4, step / 4, colour, size * SS * 0.018)
    draw.rectangle((size * SS * 0.08, size * SS * 0.08, size * SS * 0.92, size * SS * 0.92),
                   outline=colour, width=round(size * SS * 0.03))
    return big.resize((size, size), Image.Resampling.LANCZOS)


def border_strip(width, height, kind, colour, thickness):
    """Repeating horizontal border band."""
    big = canvas((width * SS, height * SS))
    draw = ImageDraw.Draw(big)
    unit = height * SS
    count = max(1, width * SS // unit)
    for index in range(count):
        x = index * unit
        if kind == "云纹":
            cloud(draw, x, 0, unit, colour, thickness * SS)
        else:
            leiwen(draw, x, 0, unit, colour, thickness * SS)
    draw.rectangle((0, 0, width * SS - 1, height * SS - 1), outline=colour,
                   width=round(thickness * SS * 0.8))
    return big.resize((width, height), Image.Resampling.LANCZOS)


def corner(size, colour):
    """Corner ornament: a quarter cloud scroll with a gold edge."""
    big = canvas(size * SS)
    draw = ImageDraw.Draw(big)
    step = size * SS
    line(draw, [(0, step), (0, 0), (step, 0)], colour, step * 0.035)
    spiral(draw, step * 0.28, step * 0.28, step * 0.02, step * 0.2, 1.0, colour,
           step * 0.03, angle=math.pi * 1.15)
    line(draw, [(step * 0.45, step * 0.1), (step * 0.72, step * 0.1)], colour, step * 0.022)
    line(draw, [(step * 0.1, step * 0.45), (step * 0.1, step * 0.72)], colour, step * 0.022)
    return big.resize((size, size), Image.Resampling.LANCZOS)


def warning_tag(size):
    """Hazard triangle, the standard tank marking."""
    big = canvas(size * SS)
    draw = ImageDraw.Draw(big)
    step = size * SS
    triangle = [(step * 0.5, step * 0.08), (step * 0.94, step * 0.88), (step * 0.06, step * 0.88)]
    draw.polygon(triangle, outline=RED, width=round(step * 0.05))
    line(draw, [(step * 0.5, step * 0.34), (step * 0.5, step * 0.62)], GOLD, step * 0.06)
    draw.ellipse((step * 0.44, step * 0.7, step * 0.56, step * 0.82), fill=GOLD)
    return big.resize((size, size), Image.Resampling.LANCZOS)


def seal_strip(width, height):
    """Red seal ribbon with a gold keyline, for stencilled markings."""
    big = canvas((width * SS, height * SS))
    draw = ImageDraw.Draw(big)
    step = height * SS
    draw.rectangle((0, 0, width * SS, step), fill=RED_RGBA)
    draw.rectangle((0, 0, width * SS - 1, step - 1), outline=GOLD, width=round(step * 0.06))
    for index in range(max(1, width * SS // step)):
        leiwen(draw, index * step + step * 0.1, step * 0.2, step * 0.6, GOLD, step * 0.04)
    return big.resize((width, height), Image.Resampling.LANCZOS)


def text_image(text, font_name, size, fill, stroke, stroke_width, spacing, vertical, plate):
    """Render text (CJK or digits) on a transparent ground."""
    path = FONTS.get(font_name, font_name)
    font = ImageFont.truetype(path, size)
    lines = text.split("\n")
    width = height = 0
    for line in lines:
        box = font.getbbox(line)
        width = max(width, box[2] - box[0])
        height += box[3] - box[1] + spacing
    height -= spacing
    image = Image.new("RGBA", (width + size, height + size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    y = size // 2
    for line in lines:
        box = font.getbbox(line)
        if vertical:
            x = (image.width - (box[2] - box[0])) // 2 - box[0]
            for char in line:
                glyph = font.getbbox(char)
                draw.text((x, y - glyph[1]), char, font=font, fill=fill,
                          stroke_width=stroke_width, stroke_fill=stroke)
                y += glyph[3] - glyph[1] + spacing
        else:
            draw.text(((image.width - (box[2] - box[0])) // 2 - box[0], y - box[1]), line,
                      font=font, fill=fill, stroke_width=stroke_width, stroke_fill=stroke)
            y += box[3] - box[1] + spacing
    image = image.crop(image.getbbox())
    if plate:
        pad = size // 3
        framed = Image.new("RGBA", (image.width + pad * 2, image.height + pad * 2), (0, 0, 0, 0))
        panel = ImageDraw.Draw(framed)
        panel.rectangle((0, 0, framed.width - 1, framed.height - 1), fill=BLACK_RGBA,
                        outline=GOLD, width=max(2, size // 22))
        framed.alpha_composite(image, (pad, pad))
        image = framed
    return image


def build_elements():
    OUT.mkdir(parents=True, exist_ok=True)
    written = []

    def save(name, image):
        image.save(OUT / name)
        written.append(name)

    save("徽记_圆云纹.png", emblem_circle(512, GOLD, None))
    save("徽记_圆龙纹.png", emblem_circle(512, BRIGHT, "assets/emblem_dragon.png"))
    save("徽记_方雷纹.png", emblem_square(512, GOLD))
    save("边条_云纹.png", border_strip(1024, 128, "云纹", GOLD, 9))
    save("边条_回纹.png", border_strip(1024, 128, "回纹", BRIGHT, 9))
    save("边条_金线.png", border_strip(1024, 64, "云纹", GOLD, 4))
    save("角饰_云纹.png", corner(256, GOLD))
    save("角饰_回纹.png", corner(256, BRIGHT))
    save("标签_危险三角.png", warning_tag(384))
    save("标签_朱红封条.png", seal_strip(768, 128))
    save("底纹_祥云平铺.png", draw_tiled("祥云", 512, PALE, 5, 4))
    save("底纹_回纹平铺.png", draw_tiled("回纹", 512, GOLD, 6, 4))
    save("底纹_鳞片平铺.png", draw_tiled("鳞片", 512, JADE, 5, 6))
    save("底纹_墨绿渐层.png", gradient(512, (14, 20, 16), (46, 90, 70)))
    save("底纹_金玉渐层.png", gradient(512, (27, 43, 34), (201, 162, 39)))
    for number in ("01", "02", "03", "05", "12"):
        save("文字_数字模板_%s.png" % number,
             text_image(number, "impact", 320, MOON, BLACK, 10, 0, False, False))
    save("文字_竖排标语.png", text_image("青\n龙\n卫\n戍", "FZSTK", 240, BRIGHT, BLACK, 8, 12, True, False))
    save("文字_横排标牌.png", text_image("龙 姬", "FZSTK", 200, BRIGHT, BLACK, 8, 0, False, True))
    save("文字_单位代号.png", text_image("PLZ-05", "arialbd", 180, MOON, BLACK, 6, 0, False, False))

    sheet = Image.new("RGBA", (1600, 1240), (24, 28, 30, 255))
    painter = ImageDraw.Draw(sheet)
    label_font = ImageFont.truetype(FONTS["msyh"], 17)
    for index, name in enumerate(written):
        with Image.open(OUT / name) as item:
            item = item.convert("RGBA")
            item.thumbnail((200, 150))
            x = 30 + (index % 7) * 220
            y = 30 + (index // 7) * 290
            sheet.alpha_composite(item, (x, y))
            painter.text((x, y + 156), name.replace(".png", ""), font=label_font,
                         fill=(220, 226, 220))
    sheet.save(OUT / "元素总览.png")
    return written


def antler_crest(size, colour, glow):
    """Branching 岁兽 horn crest, the character's strongest silhouette."""
    big = canvas(size * SS)
    draw = ImageDraw.Draw(big)
    step = size * SS
    beam = [(0.50, 0.86), (0.42, 0.70), (0.44, 0.52), (0.36, 0.38), (0.40, 0.20), (0.34, 0.06)]
    tines = [
        [(0.44, 0.66), (0.28, 0.60), (0.16, 0.46), (0.08, 0.34)],
        [(0.43, 0.50), (0.26, 0.42), (0.18, 0.28)],
        [(0.40, 0.34), (0.26, 0.26), (0.20, 0.12)],
        [(0.40, 0.20), (0.30, 0.10), (0.28, 0.00)],
        [(0.42, 0.74), (0.32, 0.78), (0.22, 0.76)],
    ]
    for mirror in (-1, 1):
        for points in [beam] + tines:
            scaled = [(step * (0.5 + mirror * (x - 0.5)), step * y) for x, y in points]
            line(draw, scaled, glow, step * 0.032)
            line(draw, scaled, colour, step * 0.019)
    skull = [(0.5, 0.94), (0.40, 0.90), (0.42, 0.78), (0.5, 0.74), (0.58, 0.78), (0.60, 0.90)]
    line(draw, [(x * step, y * step) for x, y in skull], glow, step * 0.05)
    line(draw, [(x * step, y * step) for x, y in skull], colour, step * 0.03)
    return big.resize((size, size), Image.Resampling.LANCZOS)


def ink_dragon(size, colour, edge):
    """Coiled 升墨 dragon roundel: ink body, gold outline."""
    big = canvas(size * SS)
    draw = ImageDraw.Draw(big)
    step = size * SS
    body = []
    for index in range(160):
        t = index / 159
        angle = t * math.pi * 2.2 - math.pi * 0.6
        radius = step * (0.42 - 0.2 * t)
        body.append((step * 0.52 + radius * math.cos(angle), step * 0.56 + radius * math.sin(angle)))
    widths = [step * (0.075 - 0.045 * (index / (len(body) - 1))) for index in range(len(body) - 1)]
    for index, width in enumerate(widths):
        line(draw, body[index:index + 2], edge, width * 1.6)
    for index, width in enumerate(widths):
        line(draw, body[index:index + 2], colour, width)
    head_x, head_y = body[0]
    direction = (body[0][0] - body[6][0], body[0][1] - body[6][1])
    length = math.hypot(*direction) or 1
    forward = (direction[0] / length, direction[1] / length)
    side = (-forward[1], forward[0])
    def place(forward_amount, side_amount):
        return (head_x + forward[0] * step * forward_amount + side[0] * step * side_amount,
                head_y + forward[1] * step * forward_amount + side[1] * step * side_amount)
    snout = place(0.2, 0.0)
    brow = place(0.02, -0.07)
    chin = place(0.06, 0.07)
    draw.polygon([brow, snout, chin, place(-0.12, 0.02), place(-0.1, -0.06)],
                 fill=colour, outline=edge, width=round(step * 0.016))
    line(draw, [place(0.16, -0.01), place(0.02, 0.06)], edge, step * 0.02)
    line(draw, [place(-0.04, -0.06), place(-0.02, -0.22)], edge, step * 0.022)
    line(draw, [place(0.02, -0.08), place(0.06, -0.2)], edge, step * 0.022)
    line(draw, [place(0.14, -0.02), place(0.3, -0.12)], edge, step * 0.012)
    line(draw, [place(0.14, 0.02), place(0.3, 0.12)], edge, step * 0.012)
    for index in range(6):
        t = 0.16 + index * 0.1
        point = body[int(t * 159)]
        line(draw, [point, (point[0] - step * 0.05, point[1] + step * 0.06)], edge, step * 0.02)
        line(draw, [point, (point[0] - step * 0.05, point[1] + step * 0.06)], colour, step * 0.01)
    return big.resize((size, size), Image.Resampling.LANCZOS)


def feather(size, colour, edge):
    """降白 peacock feather: black flame plumage with a gold shaft."""
    big = canvas(size * SS)
    step = size * SS
    plume = Image.new("RGBA", (int(step * 0.42), int(step * 0.9)), (0, 0, 0, 0))
    pen = ImageDraw.Draw(plume)
    width, height = plume.size
    pen.ellipse((0, 0, width - 1, height - 1), fill=colour)
    for index in range(16):
        t = (index + 0.5) / 16
        y = height * (0.06 + t * 0.88)
        half = (width / 2) * math.sqrt(max(0.0, 1 - ((y - height / 2) / (height / 2)) ** 2))
        for sign in (-1, 1):
            pen.line((width / 2 + sign * half * 0.12, y,
                      width / 2 + sign * half * 0.94, y - height * 0.02), fill=GOLD,
                     width=max(1, round(width * 0.012)))
    pen.ellipse((width * 0.26, height * 0.28, width * 0.74, height * 0.68), fill=edge)
    pen.ellipse((width * 0.34, height * 0.35, width * 0.66, height * 0.61), fill=(46, 122, 140, 255))
    plume = plume.rotate(-18, Image.Resampling.BICUBIC, expand=True)
    for side in (-1, 1):
        piece = plume if side > 0 else plume.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        spot = (int(step * 0.5 + side * step * 0.06 - piece.width / 2), int(step * 0.96 - piece.height))
        big.alpha_composite(piece, spot)
    draw = ImageDraw.Draw(big)
    draw.ellipse((step * 0.42, step * 0.88, step * 0.58, step * 0.99), fill=colour, outline=edge,
                 width=round(step * 0.014))
    return big.resize((size, size), Image.Resampling.LANCZOS)


def scale_band(width, height, colour, edge):
    """Teal dragon-scale band with a gold rim, the tail motif as an edge strip."""
    big = canvas((width * SS, height * SS))
    draw = ImageDraw.Draw(big)
    unit = height * SS * 0.75
    count = max(1, int(width * SS / unit))
    for index in range(count + 1):
        x = index * unit
        top = height * SS * 0.38
        draw.pieslice((x, top - unit * 0.5, x + unit, top + unit * 0.5), 0, 180, fill=colour)
        draw.arc((x, top - unit * 0.5, x + unit, top + unit * 0.5), 0, 180, fill=edge,
                 width=round(height * SS * 0.03))
    for row in range(2):
        top = height * SS * (0.75 + row * 0.5)
        for index in range(count + 1):
            x = index * unit + unit * 0.5
            draw.pieslice((x - unit * 0.5, top - unit * 0.5, x + unit * 0.5, top + unit * 0.5),
                          0, 180, fill=colour)
            draw.arc((x - unit * 0.5, top - unit * 0.5, x + unit * 0.5, top + unit * 0.5),
                     0, 180, fill=edge, width=round(height * SS * 0.03))
    draw.rectangle((0, 0, width * SS - 1, height * SS - 1), outline=edge, width=round(height * SS * 0.07))
    return big.resize((width, height), Image.Resampling.LANCZOS)


def bead_chain(width, height, colour):
    """Gold bead chain, her accessory signature."""
    big = canvas((width * SS, height * SS))
    draw = ImageDraw.Draw(big)
    step = height * SS
    count = max(2, int(width * SS / step))
    points = []
    for index in range(count + 1):
        t = index / count
        x = t * width * SS
        y = step * 0.5 + math.sin(t * math.pi * 4) * step * 0.22
        points.append((x, y))
    line(draw, points, colour, step * 0.05)
    for x, y in points:
        radius = step * 0.16
        draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=colour)
        inner = step * 0.06
        draw.ellipse((x - inner, y - inner, x + inner, y + inner), fill=(0, 0, 0, 0))
    return big.resize((width, height), Image.Resampling.LANCZOS)


def cross_marks(size, colour):
    """Grid of small cross badges, the sock and hem motif."""
    big = canvas(size * SS)
    draw = ImageDraw.Draw(big)
    step = size * SS
    unit = step / 4
    for row in range(4):
        for column in range(4):
            x = column * unit + unit * 0.5
            y = row * unit + unit * 0.5
            line(draw, [(x - unit * 0.16, y), (x + unit * 0.16, y)], colour, step * 0.02)
            line(draw, [(x, y - unit * 0.16), (x, y + unit * 0.16)], colour, step * 0.02)
    return big.resize((size, size), Image.Resampling.LANCZOS)


def scroll_frame(size, colour, edge):
    """Rolled scroll frame, the painting-stage motif."""
    big = canvas(size * SS)
    draw = ImageDraw.Draw(big)
    step = size * SS
    draw.rectangle((step * 0.12, step * 0.1, step * 0.88, step * 0.9), outline=colour,
                   width=round(step * 0.028))
    draw.rectangle((step * 0.16, step * 0.14, step * 0.84, step * 0.86), outline=edge,
                   width=round(step * 0.012))
    for x in (step * 0.12, step * 0.88):
        draw.ellipse((x - step * 0.05, step * 0.06, x + step * 0.05, step * 0.94),
                     fill=(0, 0, 0, 0), outline=colour, width=round(step * 0.026))
    for index in range(3):
        y = step * (0.28 + index * 0.22)
        line(draw, [(step * 0.3, y), (step * 0.7, y)], edge, step * 0.012)
    return big.resize((size, size), Image.Resampling.LANCZOS)


def seal_char(char, colour):
    """Red seal stamp carrying a single character."""
    big = canvas(256 * SS)
    draw = ImageDraw.Draw(big)
    step = 256 * SS
    draw.rectangle((step * 0.06, step * 0.06, step * 0.94, step * 0.94), outline=colour,
                   width=round(step * 0.07))
    font = ImageFont.truetype(FONTS["STXINGKA"], int(step * 0.62))
    box = font.getbbox(char)
    draw.text(((step - (box[2] - box[0])) / 2 - box[0], (step - (box[3] - box[1])) / 2 - box[1]),
              char, font=font, fill=colour)
    return big.resize((256, 256), Image.Resampling.LANCZOS)


def build_sui_elements():
    """Elements derived from 祀 / 岁兽, saved under assets/elements/sui."""
    SUI.mkdir(parents=True, exist_ok=True)
    written = []

    def save(name, image):
        image.save(SUI / name)
        written.append(name)

    save("徽记_岁兽角纹.png", antler_crest(512, INK, "#C9A227"))
    save("徽记_升墨蛟龙.png", ink_dragon(512, INK, GOLD))
    save("徽记_降白羽纹.png", feather(512, INK, MOON))
    save("边条_青鳞纹.png", scale_band(1024, 128, TEAL, GOLD))
    save("边条_金珠链.png", bead_chain(1024, 96, GOLD))
    save("底纹_十字徽记.png", cross_marks(512, GOLD))
    save("边框_画卷.png", scroll_frame(512, GOLD, DEEP_TEAL))
    save("印章_祀.png", seal_char("祀", RED))
    save("底纹_薄荷渐层.png", gradient(512, (27, 79, 90), (185, 214, 180)))

    sheet = Image.new("RGBA", (1400, 780), (20, 24, 26, 255))
    painter = ImageDraw.Draw(sheet)
    label_font = ImageFont.truetype(FONTS["msyh"], 18)
    for index, name in enumerate(written):
        with Image.open(SUI / name) as item:
            item = item.convert("RGBA")
            item.thumbnail((220, 220))
            x = 30 + (index % 5) * 270
            y = 40 + (index // 5) * 350
            sheet.alpha_composite(item, (x, y))
            painter.text((x, y + 240), name.replace(".png", ""), font=label_font,
                         fill=(220, 226, 220))
    sheet.save(SUI / "元素总览.png")
    return written


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", nargs="?", default="elements",
                        choices=["elements", "text", "sui"])
    parser.add_argument("text", nargs="?", default="青龙")
    parser.add_argument("--font", default="FZSTK")
    parser.add_argument("--size", type=int, default=240)
    parser.add_argument("--fill", default=BRIGHT)
    parser.add_argument("--stroke", default=BLACK)
    parser.add_argument("--stroke-width", type=int, default=8)
    parser.add_argument("--spacing", type=int, default=10)
    parser.add_argument("--vertical", action="store_true")
    parser.add_argument("--plate", action="store_true")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.command == "elements":
        for name in build_elements():
            print("wrote", name)
        print("wrote 元素总览.png")
        return
    if args.command == "sui":
        for name in build_sui_elements():
            print("wrote sui/" + name)
        print("wrote sui/元素总览.png")
        return
    image = text_image(args.text, args.font, args.size, args.fill, args.stroke,
                       args.stroke_width, args.spacing, args.vertical, args.plate)
    out = args.out or OUT / ("文字_%s.png" % args.text.replace("\n", "_"))
    out.parent.mkdir(parents=True, exist_ok=True)
    image.save(out)
    print("wrote", out, image.size)


if __name__ == "__main__":
    sys.exit(main())
