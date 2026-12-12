"""Orthographic design views and visible-surface decal baking for one vehicle."""
import json
import math
import os
import re
import shutil
import tempfile
from functools import cached_property, lru_cache
from pathlib import Path

import numpy as np
from PIL import Image

from uv_map import load_glb, load_obj
from surface_blocks import KINDS, SurfaceBlocks, instance_cache

ROOT = Path(__file__).resolve().parents[1]
VIEWS = {"右侧": (0, 0, 1), "左侧": (0, 0, -1), "车顶": (0, 1, 0),
         "车首": (1, 0, 0), "车尾": (-1, 0, 0), "右前斜视": (0.55, 0.46, 1),
         "左后斜视": (-0.55, 0.46, -1)}
CANVAS = (1600, 960)


def reference(path):
    path = Path(path).resolve()
    return str(path.relative_to(ROOT) if path.is_relative_to(ROOT) else path)


def read_skin_template(blk, folder):
    """Read TGA sizes and map the model's game texture names to editable files."""
    files, parts, aliases, replacements = {}, [], {}, set()
    text = re.sub(r"//[^\n]*", "", blk.read_text(encoding="utf-8-sig"))
    for kind, body in re.findall(r"\b(set_tex|replace_tex)\s*\{([^{}]*)\}", text):
        fields = dict(re.findall(r'\b(from|to|param)\s*:\s*t\s*=\s*"([^"]*)"', body))
        name = fields.get("to")
        if not name:
            continue
        if (Path(name).name != name or any(c in name for c in "/\\:")
                or not name.lower().endswith(".tga")):
            raise ValueError(f"模板贴图必须是同目录 TGA 文件：{name}")
        if name not in files:
            with Image.open(folder / name) as image:
                if image.format != "TGA":
                    raise ValueError(f"模板文件不是 TGA 图像：{name}")
                files[name] = image.size
        part = Path(name).stem
        source = Path(fields.get("from", part).rstrip("*")).stem.casefold()
        if kind == "replace_tex":
            if re.search(r"(?:^|_)(?:n|normal|nm|camo|spec|specular|roughness|metalness|ao)(?:_|$)", source):
                continue
            replacements.add(part)
        elif fields.get("param") != "camo_skin_tex":
            continue
        if part not in parts:
            parts.append(part)
        if source:
            aliases[source] = parts.index(part)
    if not parts:
        raise ValueError("清单缺少可用于模型表面排图的颜色贴图")
    return files, parts, aliases, replacements


class Vehicle:
    """Model, official textures and .blk of one vehicle, read from a config."""

    def __init__(self, config):
        base = ROOT
        if isinstance(config, (str, Path)):
            path = Path(config)
            if not path.is_absolute():
                path = ROOT / ("vehicles/%s.json" % config if not path.suffix else path)
            config = json.loads(path.read_text(encoding="utf-8"))
            if path.parent != ROOT/"vehicles":
                base = path.parent
        if not isinstance(config, dict):
            raise ValueError("载具配置应为包含 model、template、blk 的 JSON 对象")
        self.config = dict(config)
        for key in ("model", "template", "blk"):
            relative = Path(config[key])
            target = base / relative
            if not target.exists() and (ROOT/relative).exists():
                target = ROOT/relative
            self.config[key] = reference(target)
        self.name = str(config.get("name", "vehicle"))
        self.model = (ROOT / self.config["model"]).resolve()
        self.template = (ROOT / self.config["template"]).resolve()
        self.blk = (ROOT / self.config["blk"]).resolve()
        self.midline = float(config.get("mirror_z", 0))
        if not math.isfinite(self.midline):
            raise ValueError("镜像中线必须是有限的 Z 坐标")
        if not self.model.is_file():
            raise ValueError(f"缺少模型：{self.model}")
        self.files, self.parts, self.texture_slots, self.replace_parts = read_skin_template(self.blk, self.template)
        cutout = config.get("tiled_cutout")
        self.tiled_cutout_slot = self.parts.index(cutout) if cutout else -1

    def size(self, part):
        return next(size for name, size in self.files.items() if Path(name).stem == part)

    @cached_property
    def cutout_alpha(self):
        part = self.parts[self.tiled_cutout_slot]
        with Image.open(self.template / (part + ".tga")) as source:
            return np.asarray(source.getchannel("A"))

    def proof_texture(self, part, image):
        result = image.convert("RGBA")
        category = self.config.get("category")
        if (part in self.replace_parts and (category in ("tanks", "ships") or
                                            (not category and self.config.get("community_base")))
                and result.getchannel("A").getextrema() == (0, 0)):
            result.putalpha(255)
        return result


def fragments(points, size):
    """Yield triangle IDs, pixel coordinates and barycentrics at texel centres."""
    width, height = size
    limit = np.array([width - 1, height - 1])
    low = np.maximum(0, np.ceil(points.min(axis=1) - 0.5).astype(int))
    high = np.minimum(limit, np.floor(points.max(axis=1) - 0.5).astype(int))
    extent = high - low + 1
    valid = np.flatnonzero((extent > 0).all(axis=1))
    powers = np.ceil(np.log2(extent[valid])).astype(int)
    for power in np.unique(powers, axis=0):
        ids = valid[(powers == power).all(axis=1)]
        tile_w, tile_h = 2 ** power
        offsets_y, offsets_x = np.indices((tile_h, tile_w), dtype=np.int32)
        offsets_x, offsets_y = offsets_x.ravel(), offsets_y.ravel()
        step = max(1, 200000 // len(offsets_x))
        for start in range(0, len(ids), step):
            batch = ids[start:start + step]
            first, second, third = points[batch].transpose(1, 0, 2)
            side_a, side_b = second - first, third - first
            det = side_a[:, 0] * side_b[:, 1] - side_a[:, 1] * side_b[:, 0]
            safe = np.where(abs(det) > 1e-10, det, 1)[:, None]
            xpos = low[batch, 0, None] + offsets_x
            ypos = low[batch, 1, None] + offsets_y
            dx, dy = xpos + 0.5 - first[:, 0, None], ypos + 0.5 - first[:, 1, None]
            weight_a = (dx * side_b[:, 1, None] - dy * side_b[:, 0, None]) / safe
            weight_b = (dy * side_a[:, 0, None] - dx * side_a[:, 1, None]) / safe
            inside = ((abs(det[:, None]) > 1e-10) & (weight_a >= -1e-7)
                      & (weight_b >= -1e-7) & (weight_a + weight_b <= 1.0000001)
                      & (xpos < width) & (ypos < height))
            rows, cols = np.nonzero(inside)
            if len(rows):
                yield (batch[rows], xpos[rows, cols], ypos[rows, cols],
                       weight_a[rows, cols], weight_b[rows, cols])


def interp(triangles, ids, first, second):
    corners = triangles[ids]
    return (corners[:, 0] + first[:, None] * (corners[:, 1] - corners[:, 0])
            + second[:, None] * (corners[:, 2] - corners[:, 0]))


def camera_axes(yaw, pitch):
    yaw, pitch = map(math.radians, (yaw, pitch))
    right = [math.cos(yaw), 0, -math.sin(yaw)]
    direction = [math.sin(yaw)*math.cos(pitch), math.sin(pitch), math.cos(yaw)*math.cos(pitch)]
    return np.array([right, -np.cross(direction, right), direction])


def layer_camera(layer):
    return tuple(layer["camera"]) if "camera" in layer else layer["view"]


def block_union(members):
    if not members or not all(isinstance(item, str) and item.startswith(("面板/", "UV岛/"))
                              for item in members):
        raise ValueError("组合选区需要至少一个有效的面板或 UV 岛")
    return tuple(sorted(set(members)))


class MeshGeometry:
    """Triangle groups and UVs, optionally matched to a skin template's parts."""

    def __init__(self, path, parts=None):
        if path.suffix.lower() == ".glb":
            meshes, materials = load_glb(str(path), studio=True)
        elif path.suffix.lower() == ".obj":
            meshes, materials = load_obj(str(path), studio=True)
        else:
            raise ValueError("请选择解包导出的 OBJ 或已展开节点变换的 GLB")
        self.meshes = list(meshes)
        self.material_names = list(parts) if parts is not None else []
        face_count = sum(len(mesh) for mesh in meshes.values())
        if not face_count:
            raise ValueError("模型没有带 UV 的三角面")
        self.xyz = np.empty((face_count, 3, 3), dtype=np.float32)
        self.uv = np.empty((face_count, 3, 2), dtype=np.float32)
        self.part = np.empty(face_count, dtype=np.int32)
        self.group = np.empty(face_count, dtype=np.int32)
        material_slots = {}
        start = 0
        for group, mesh_name in enumerate(self.meshes):
            mesh = meshes.pop(mesh_name)
            stop = start + len(mesh)
            self.group[start:stop] = group
            for face, (mat, tri) in enumerate(mesh, start):
                if mat not in material_slots:
                    texture = Path(materials.get(mat) or "")
                    if parts is None:
                        # Keep separate shader slots even when they share a diffuse texture.
                        name = mat or "accessories"
                        if texture.stem and not name.startswith(texture.stem):
                            name = f"{texture.stem}__{name}"
                        material_slots[mat] = len(self.material_names)
                        self.material_names.append(name)
                    else:
                        slot = self.slot(texture.name)
                        material_slots[mat] = slot if slot >= 0 else self.slot(mat or "")
                if len(tri) != 3:
                    raise ValueError("需要三角化模型")
                self.uv[face], self.xyz[face] = zip(*tri)
                self.part[face] = material_slots[mat]
            start = stop
        if parts is not None and self.part.max() < 0:
            raise ValueError("模型没有与模板匹配的可涂 UV 面，请核对 MTL 材质和 .blk 贴图名称")
        if path.suffix.lower() == ".obj":
            self.uv[:, :, 1] = 1 - self.uv[:, :, 1]
        if not np.isfinite(self.xyz).all() or not np.isfinite(self.uv).all():
            raise ValueError("模型存在无效顶点或 UV")

    def slot(self, texture_name):
        """Part index for a texture file name, or -1 for shared camo and accessories."""
        for part in sorted(self.material_names, key=len, reverse=True):
            if texture_name.startswith(part):
                return self.material_names.index(part)
        return -1


class Model(MeshGeometry):
    def __init__(self, vehicle):
        self.vehicle = vehicle
        super().__init__(vehicle.model, vehicle.parts)
        normals = np.cross(self.xyz[:, 1] - self.xyz[:, 0], self.xyz[:, 2] - self.xyz[:, 0])
        self.normal = normals / np.maximum(np.linalg.norm(normals, axis=1)[:, None], 1e-12)

    def slot(self, texture_name):
        name = texture_name.casefold()
        for alias in sorted(self.vehicle.texture_slots, key=len, reverse=True):
            if name == alias or name.startswith((alias + "_", alias + ".")):
                return self.vehicle.texture_slots[alias]
        return super().slot(texture_name)

    @cached_property
    def blocks(self):
        return SurfaceBlocks(self)

    def scope_ids(self, scope):
        if not scope:
            return -1, -1, -1, -1
        kind, name = scope.split("/", 1)
        if kind == "材质":
            return self.vehicle.parts.index(name), -1, -1, -1
        if kind == "网格":
            return -1, self.meshes.index(name), -1, -1
        if kind in KINDS:
            entry = self.blocks.keys.get(scope)
            if entry is None:
                raise ValueError(f"当前模型中找不到此分块：{scope}")
            level, block = entry
            return (-1, -1, block, -1) if level == 0 else (-1, -1, -1, block)
        raise ValueError(f"未知部件：{scope}")

    @instance_cache(64)
    def opposite(self, scope):
        if isinstance(scope, tuple):
            selected = self.scoped_faces(scope)
            twins = {self.opposite(member) for member in scope}
            matched = [twin for twin in twins if twin is not None and
                       (twin in scope or np.isin(self.scoped_faces(twin), selected).all())]
            return block_union(matched) if matched else None
        if scope.startswith(("面板/", "UV岛/")):
            return self.blocks.counterpart(scope)
        if scope.startswith("网格/"):
            name = scope[3:]
            twin = re.sub(r"(?<=_)[lr](?=_|$)", lambda hit: "r" if hit[0] == "l" else "l", name)
            if twin in self.meshes:
                return "网格/" + twin
        return scope

    @instance_cache(48)
    def scoped_faces(self, scope):
        if isinstance(scope, tuple):
            members = block_union(scope)
            ids = [[], []]
            for member in members:
                if member not in self.blocks.keys:
                    raise ValueError(f"当前模型中找不到此分块：{member}")
                level, block = self.blocks.keys[member]
                ids[level].append(block)
            return np.flatnonzero(np.isin(self.blocks.ids[:, 0], ids[0]) | np.isin(self.blocks.ids[:, 1], ids[1]))
        slot, group, panel, island = self.scope_ids(scope)
        if slot >= 0:
            return np.flatnonzero(self.part == slot)
        if group >= 0:
            return np.flatnonzero(self.group == group)
        if panel >= 0 or island >= 0:
            return np.flatnonzero(self.blocks.ids[:, int(island >= 0)] == max(panel, island))
        return np.arange(len(self.part))

    def scope_contains(self, scope, face):
        if scope is None:
            return False
        if isinstance(scope, tuple):
            faces = self.scoped_faces(scope)
            index = np.searchsorted(faces, face)
            return index < len(faces) and faces[index] == face
        slot, group, panel, island = self.scope_ids(scope)
        return ((slot < 0 or self.part[face] == slot) and (group < 0 or self.group[face] == group)
                and (panel < 0 or self.blocks.ids[face, 0] == panel)
                and (island < 0 or self.blocks.ids[face, 1] == island))

    @instance_cache(128)
    def scopes_overlap(self, first, second):
        if not first or not second or first == second:
            return True
        return np.intersect1d(self.scoped_faces(first), self.scoped_faces(second), assume_unique=True).size > 0

    def texel_coverage(self, faces, size):
        counts = np.zeros(size[::-1], np.int32)
        for _, xpos, ypos, _, _ in fragments(self.uv[faces]*size, size):
            np.add.at(counts, (ypos, xpos), 1)
        return counts

    @instance_cache(6)
    def atlas_coverage(self, slot):
        return self.texel_coverage(np.flatnonzero(self.part == slot), self.vehicle.size(self.vehicle.parts[slot]))

    @instance_cache(8)
    def region_atlases(self, scope):
        faces = self.scoped_faces(scope)
        result = {}
        for slot in np.unique(self.part[faces]):
            part = self.vehicle.parts[slot]
            local = faces[self.part[faces] == slot]
            coverage = self.texel_coverage(local, self.vehicle.size(part))
            selected = coverage > 0
            allowed = selected & (coverage == self.atlas_coverage(slot)) if isinstance(scope, tuple) else selected
            result[part] = (Image.fromarray(allowed.astype("u1")*255), int(selected.sum()-allowed.sum()))
        return result

    def block_masks(self, scope):
        return {name: entry[0] for name, entry in self.region_atlases(scope).items()}

    def block_mask(self, scope):
        (item,) = self.block_masks(scope).items()
        return item

    @instance_cache(48)
    def fitted(self, name, scope=""):
        direction = np.array(VIEWS[name], dtype=float)
        yaw = math.degrees(math.atan2(direction[0], direction[2]))
        pitch = math.degrees(math.atan2(direction[1], math.hypot(direction[0], direction[2])))
        if name == "车顶":
            yaw = -90
        return self.fit_camera(yaw, pitch, scope, 70)

    def fit_camera(self, yaw, pitch, scope, margin=100):
        axes = camera_axes(yaw, pitch)
        points = self.xyz[self.scoped_faces(scope)].reshape(-1, 3) @ axes.T
        low, high = points.min(0), points.max(0)
        center = ((low + high) / 2) @ axes
        scale = min((np.array(CANVAS) - margin) / np.maximum(high[:2] - low[:2], 1e-8))
        return (yaw, pitch, *center, scale)

    def matrix(self, camera, reflected=False):
        if isinstance(camera, str):
            camera = self.fitted(camera)
        yaw, pitch, *center, scale = camera
        axes = camera_axes(yaw, pitch)
        axes[:2] *= scale
        transform = np.eye(4)
        transform[:3, :3] = axes
        transform[:3, 3] = -axes @ center + [CANVAS[0]/2, CANVAS[1]/2, 0]
        if reflected:
            transform[:, 3] += 2 * self.vehicle.midline * transform[:, 2]
            transform[:, 2] *= -1
        return transform

    @instance_cache(3)
    def view(self, name, scope="", reflected=False):
        matrix = self.matrix(name, reflected)
        coords = (self.xyz @ matrix[:3, :3].T + matrix[:3, 3]).astype(np.float32)
        allowed = self.scoped_faces(scope)
        winner = np.zeros(CANVAS[::-1], dtype=np.int64)
        floor = coords[:, :, 2].min()
        stride = len(coords) + 1
        cutout = getattr(self.vehicle, "tiled_cutout_slot", -1)
        for local, xpos, ypos, first, second in fragments(coords[allowed, :, :2], CANVAS):
            ids = allowed[local]
            depth = interp(coords[:, :, 2:], ids, first, second)[:, 0]
            key = np.rint((depth - floor) * 1e6).astype(np.int64) * stride + ids + 1
            if cutout >= 0:
                tiled = np.flatnonzero(self.part[ids] == cutout)
                alpha = self.vehicle.cutout_alpha
                uv = interp(self.uv, ids[tiled], first[tiled], second[tiled]) % 1
                cols, rows = np.floor(uv * alpha.shape[::-1]).astype(int).T
                key[tiled[alpha[rows, cols] < 128]] = 0
            np.maximum.at(winner, (ypos, xpos), key)
        face = (winner % stride - 1).astype(np.int32)
        visible = face >= 0
        shade = np.clip(abs(self.normal @ np.array([0.36, 0.83, 0.42])) * 0.48 + 0.52, 0, 1)
        white = np.full((*face.shape, 3), [37, 45, 47], dtype=np.uint8)
        white[visible] = (shade[face[visible], None] * [241, 243, 239]).astype(np.uint8)
        return coords, face, Image.fromarray(white)

    def project(self, layer, overlays):
        artwork = Image.new("RGBA", CANVAS)
        art, origin = placement(layer)
        artwork.alpha_composite(art, origin)
        bounds = artwork.getbbox()
        if not bounds:
            return
        pixels = np.asarray(artwork)
        scope = layer.get("scope", "")
        primary = self.project_side(layer_camera(layer), scope, False, pixels, bounds)
        twin = self.opposite(scope) if layer.get("mirror") else None
        mirror = self.project_side(layer_camera(layer), twin, True, pixels, bounds) if twin is not None else {}
        masks = self.block_masks(scope) if isinstance(scope, tuple) else {}
        for part in set(primary) | set(mirror):
            paint = primary.get(part)
            if paint is None:
                paint = mirror[part]
            elif part in mirror:
                other = mirror[part]
                take = other[:, :, 3] > paint[:, :, 3]
                paint[take] = other[take]
            if part in masks:
                paint[np.asarray(masks[part]) == 0] = 0
            overlays[part].alpha_composite(Image.fromarray(paint))

    def project_side(self, camera, scope, reflected, pixels, bounds):
        coords, face, _ = self.view(camera, scope, reflected)
        region = face[bounds[1]:bounds[3], bounds[0]:bounds[2]]
        visible_ids = np.unique(region[region >= 0])
        maps = {}
        for slot, part in enumerate(self.vehicle.parts):
            ids = visible_ids[self.part[visible_ids] == slot]
            if not ids.size:
                continue
            size = self.vehicle.size(part)
            paint = np.zeros((*size[::-1], 4), np.uint8)
            for local, xpos, ypos, first, second in fragments(self.uv[ids] * size, size):
                tri = ids[local]
                screen = interp(coords[:, :, :2], tri, first, second)
                base = np.floor(screen - 0.5).astype(int)
                frac = screen - 0.5 - base
                covered = np.zeros(len(tri))
                opacity = np.zeros(len(tri))
                color = np.zeros((len(tri), 3))
                for off_x, off_y in ((0, 0), (1, 0), (0, 1), (1, 1)):
                    sx = (base[:, 0] + off_x).clip(0, CANVAS[0] - 1)
                    sy = (base[:, 1] + off_y).clip(0, CANVAS[1] - 1)
                    weight = (1 - abs(frac[:, 0] - off_x)) * (1 - abs(frac[:, 1] - off_y))
                    weight *= face[sy, sx] == tri
                    weight *= ((base[:, 0] + off_x == sx) & (base[:, 1] + off_y == sy))
                    rgba = pixels[sy, sx]
                    covered += weight
                    alpha = weight * rgba[:, 3]
                    opacity += alpha
                    color += alpha[:, None] * rgba[:, :3]
                use = opacity > 0
                values = np.column_stack([color[use] / opacity[use, None], opacity[use] / covered[use]])
                paint[ypos[use], xpos[use]] = np.rint(values).clip(0, 255).astype(np.uint8)
            maps[part] = paint
        return maps

    def proof(self, name, overlays):
        coords, face, white = self.view(name)
        rgb = np.asarray(white).copy()
        for slot, part in enumerate(self.vehicle.parts):
            ypos, xpos = np.nonzero((face >= 0) & (self.part[face] == slot))
            ids = face[ypos, xpos]
            pts = coords[ids, :, :2]
            side_a, side_b = pts[:, 1] - pts[:, 0], pts[:, 2] - pts[:, 0]
            dx, dy = xpos + 0.5 - pts[:, 0, 0], ypos + 0.5 - pts[:, 0, 1]
            det = side_a[:, 0] * side_b[:, 1] - side_a[:, 1] * side_b[:, 0]
            uv = interp(self.uv, ids, (dx * side_b[:, 1] - dy * side_b[:, 0]) / det,
                        (dy * side_a[:, 0] - dx * side_a[:, 1]) / det)
            atlas = np.asarray(overlays[part])
            height, width = atlas.shape[:2]
            tiled = slot == getattr(self.vehicle, "tiled_cutout_slot", -1)
            if tiled:
                uv %= 1
            tx, ty = np.floor(uv * [width, height]).astype(int).T
            rgba = atlas[ty.clip(0, height - 1), tx.clip(0, width - 1)]
            alpha = 1 if tiled else rgba[:, 3:] / 255
            rgb[ypos, xpos] = rgb[ypos, xpos] * (1 - alpha) + rgba[:, :3] * alpha
        return Image.fromarray(rgb)


@lru_cache(maxsize=8)
def _decode_artwork(content):
    from io import BytesIO

    with Image.open(BytesIO(content)) as image:
        return image.convert("RGBA")


def source(path):
    return _decode_artwork((ROOT / path).read_bytes())


@lru_cache(maxsize=8)
def _resize_and_rotate(resize, size, angle):
    # A bound method keys the cached transform to the actual decoded image.
    scaled = resize(size, Image.Resampling.LANCZOS)
    return scaled.rotate(angle, Image.Resampling.BICUBIC, expand=True)


def transformed(asset, width, angle):
    art = source(asset)
    size = (width, max(1, round(width * art.height / art.width)))
    return _resize_and_rotate(art.resize, size, angle)


def placement(layer):
    if layer.get("tile"):
        pattern = source(layer["asset"])
        width = layer.get("width", pattern.width)
        if width != pattern.width:
            pattern = transformed(layer["asset"], width, 0)
        angle = math.radians(layer.get("angle", 0))
        rotation = np.array([[math.cos(angle), -math.sin(angle)], [math.sin(angle), math.cos(angle)]])
        offset = -rotation @ [layer.get("x", 0), layer.get("y", 0)]
        corners = np.array([(0, 0), (CANVAS[0], 0), (0, CANVAS[1]), CANVAS]) @ rotation.T + offset
        low = np.floor(corners.min(0)).astype(int)-2
        high = np.ceil(corners.max(0)).astype(int)+2
        cols = np.arange(low[0], high[0]) % pattern.width
        rows = np.arange(low[1], high[1]) % pattern.height
        repeat = Image.fromarray(np.asarray(pattern)[rows[:, None], cols])
        if layer.get("angle", 0) % 360 == 0 and np.array_equal(offset, np.rint(offset)):
            left, top = (offset-low).astype(int)
            tiled = repeat.crop((left, top, left+CANVAS[0], top+CANVAS[1]))
        else:
            mapping = np.column_stack((rotation, offset-low)).ravel()
            tiled = repeat.transform(CANVAS, Image.Transform.AFFINE, mapping, Image.Resampling.BILINEAR)
        opacity = float(layer.get("opacity", 1.0))
        if opacity < 1:
            alpha = np.asarray(tiled.getchannel("A")).astype(float) * opacity
            tiled.putalpha(Image.fromarray(alpha.astype(np.uint8)))
        return tiled, (0, 0)
    rotated = transformed(layer["asset"], layer["width"], layer["angle"])
    return rotated, (round(layer["x"] - rotated.width / 2), round(layer["y"] - rotated.height / 2))


def read_project(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if (not isinstance(data, dict) or data.get("format") not in ("plz05-projection-1", "vehicle-studio-2")
            or data.get("canvas") != list(CANVAS) or not isinstance(data.get("layers"), list)):
        raise ValueError("方案版本或画布尺寸不匹配")
    for layer in data["layers"]:
        if not isinstance(layer, dict):
            raise ValueError("无效图层")
        if "camera" in layer:
            camera = layer["camera"]
            if (not isinstance(camera, list) or len(camera) != 6 or not all(map(math.isfinite, camera))
                    or camera[-1] <= 0 or abs(camera[1]) > 90):
                raise ValueError("图层投影视角无效")
        elif layer.get("view") not in VIEWS:
            raise ValueError("素材视角无效")
        if isinstance(layer.get("scope"), list):
            layer["scope"] = block_union(layer["scope"])
        if not isinstance(layer.get("scope", ""), (str, tuple)) or type(layer.get("mirror", False)) is not bool:
            raise ValueError("图层的部件或镜像设置无效")
        image = source(layer["asset"])
        if layer.get("tile"):
            if not 0 < float(layer.get("opacity", 1)) <= 1:
                raise ValueError("底纹透明度无效")
            if data["format"] == "plz05-projection-1":
                layer.update(width=image.width, angle=0, x=0, y=0)
        max_width = max(3200, image.width) if layer.get("tile") else 3200
        if (type(layer["width"]) is not int or not 1 <= layer["width"] <= max_width
                or not all(math.isfinite(layer[key]) for key in ("x", "y", "angle"))):
            raise ValueError("素材位置或大小无效")
    groups = data.get("groups", {})
    if not isinstance(groups, dict):
        raise ValueError("组合选区列表无效")
    for name, members in groups.items():
        if not name.strip() or not isinstance(members, list):
            raise ValueError("命名选区无效")
        groups[name] = block_union(members)
    active = data.get("active_group")
    if active is not None and (not isinstance(active, str) or active not in groups):
        raise ValueError("当前组合选区无效")
    return data


def read_plan(path):
    return read_project(path)["layers"]


def write_plan(path, layers, vehicle=None, groups=None, active_group=None):
    data = {"format": "vehicle-studio-2", "canvas": list(CANVAS), "layers": layers}
    if vehicle:
        data["vehicle"] = vehicle.config
    if groups:
        data["groups"] = groups
        if active_group is not None:
            data["active_group"] = active_group
    path = Path(path)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        temp_path = Path(temp.name)
    try:
        temp_path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
        os.replace(temp_path, path)
    finally:
        temp_path.unlink(missing_ok=True)


def bake_skin(model, layers, skin, preview_folder=None):
    """Write just the game manifest and textures; collect proofs only for a full export."""
    vehicle = model.vehicle
    for layer in layers:
        model.scoped_faces(layer.get("scope", ""))
    skin.mkdir()
    overlays = {part: Image.new("RGBA", vehicle.size(part)) for part in vehicle.parts}
    for layer in layers:
        model.project(layer, overlays)
    for filename, size in vehicle.files.items():
        part = Path(filename).stem
        if part in overlays and overlays[part].getbbox():
            with Image.open(vehicle.template / filename) as base:
                base = base.convert("RGBA")
                if part in vehicle.replace_parts:
                    # A direct replacement keeps the game's transparency / camo mask.
                    merged = Image.composite(overlays[part], base, overlays[part].getchannel("A"))
                    merged.putalpha(base.getchannel("A"))
                else:
                    merged = Image.alpha_composite(base, overlays[part])
                merged.save(skin / filename)
            if preview_folder is not None:
                overlays[part].save(preview_folder / (part + ".png"))
        else:
            shutil.copyfile(vehicle.template / filename, skin / filename)
        with Image.open(skin / filename) as saved:
            if saved.size != size:
                raise ValueError(filename)
            if preview_folder is not None and part in overlays:
                overlays[part] = vehicle.proof_texture(part, saved)
    shutil.copyfile(vehicle.blk, skin / vehicle.blk.name)
    return overlays if preview_folder is not None else None


def bake(model, layers, folder, groups=None, active_group=None):
    vehicle = model.vehicle
    for scope in (groups or {}).values():
        model.scoped_faces(scope)
    folder.mkdir(parents=True, exist_ok=False)
    skin = folder / ("PLZ05_projection" if vehicle.name == "PLZ-05" else vehicle.blk.stem + "_projection")
    overlays = bake_skin(model, layers, skin, folder)
    write_plan(folder / "方案.json", layers, vehicle, groups, active_group)
    checks = ["右前斜视", "右侧"]
    if any(layer.get("mirror") for layer in layers):
        checks.append("左侧")
    for index, camera in enumerate(dict.fromkeys([layer_camera(layer) for layer in layers] + checks)):
        name = camera if isinstance(camera, str) else f"轨道_{index+1:02d}"
        model.proof(camera, overlays).save(folder / ("回贴_" + name + ".png"))
    return overlays
