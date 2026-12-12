"""Editable surface panels and UV islands on an already unpacked triangle model."""
from functools import cached_property, lru_cache
from hashlib import blake2s
import re

import numpy as np

from uv_map import face_label

KINDS = ("面板", "UV岛")
PALETTE = ((73, 173, 153), (237, 161, 86), (129, 154, 214), (215, 122, 145),
           (158, 193, 109), (173, 134, 209), (105, 187, 211), (218, 197, 107),
           (92, 147, 199), (212, 148, 107), (114, 199, 165), (210, 137, 187))


def instance_cache(size):
    """Keep large lookup results for the lifetime of their model."""
    def decorate(method):
        @cached_property
        def cached(instance):
            return lru_cache(size)(method.__get__(instance))
        return cached
    return decorate


def components(vertices, owner):
    """Join exactly two triangles sharing an edge within the same design scope."""
    start = vertices.ravel()
    end = np.roll(vertices, -1, axis=1).ravel()
    keys = np.column_stack((np.repeat(owner, 3), np.minimum(start, end), np.maximum(start, end)))
    order = np.lexsort(keys.T[::-1])
    edges = keys[order]
    same = (edges[:-1] == edges[1:]).all(axis=1)
    pair = same & ~np.r_[False, same[:-1]] & ~np.r_[same[1:], False] & (edges[:-1, 1] != edges[:-1, 2])
    parent = list(range(len(vertices)))

    def root(face):
        while face != parent[face]:
            parent[face] = parent[parent[face]]
            face = parent[face]
        return face

    for first, second in zip((order[:-1][pair]//3).tolist(), (order[1:][pair]//3).tolist()):
        parent[root(first)] = root(second)
    return np.unique([root(face) for face in range(len(vertices))], return_inverse=True)[1]


class SurfaceBlocks:
    def __init__(self, model):
        self.model = model
        paint = np.flatnonzero(model.part >= 0)
        self.ids = np.full((len(model.part), 2), -1, dtype=np.int32)
        self.keys, self.names, self.stats = {}, [], []
        corners = np.concatenate((model.xyz[paint], model.uv[paint]), axis=2)
        points, mapped = np.unique(np.round(corners.reshape(-1, 5).astype(float), 5), axis=0, return_inverse=True)
        joined = mapped.reshape(-1, 3)
        positions = np.unique(points[:, :3], axis=0, return_inverse=True)[1][joined]
        normal = model.normal[paint]
        axis = np.abs(normal).argmax(axis=1)
        direction = axis*2 + (normal[np.arange(len(normal)), axis] < 0)
        material_mesh = model.group[paint]*len(model.vehicle.parts) + model.part[paint]
        canonical = np.sort(joined, axis=1)
        triangles = model.xyz[paint]
        weight = np.linalg.norm(np.cross(triangles[:, 1]-triangles[:, 0],
                                         triangles[:, 2]-triangles[:, 0]), axis=1).astype(float)
        weight = np.maximum(weight, 1e-20)
        for level, (verts, owner) in enumerate(((positions, material_mesh*6+direction), (joined, material_mesh))):
            labels = components(verts, owner)
            order = np.lexsort((canonical[:, 2], canonical[:, 1], canonical[:, 0], labels))
            starts = np.r_[0, np.flatnonzero(np.diff(labels[order]))+1]
            first = paint[order[starts]]
            self.ids[paint, level] = labels
            area = np.add.reduceat(weight[order], starts)
            center = np.add.reduceat((triangles.mean(axis=1)*weight[:, None])[order], starts) / area[:, None]
            low = np.minimum.reduceat(triangles.min(axis=1)[order], starts)
            high = np.maximum.reduceat(triangles.max(axis=1)[order], starts)
            outward = np.add.reduceat((normal*weight[:, None])[order], starts)
            self.stats.append((model.part[first], model.group[first], center, low, high, area, outward))
            names = []
            for block, faces in enumerate(np.split(order, starts[1:])):
                slot, group = model.part[first[block]], model.group[first[block]]
                digest = blake2s(points[canonical[faces]].astype("<f4").tobytes(), digest_size=6).hexdigest()
                scope = (f"{KINDS[level]}/{model.vehicle.parts[slot]}/{model.meshes[group]} · "
                         f"{face_label(outward[block])} · {digest}")
                if scope in self.keys:
                    scope += f" · {block}"
                self.keys[scope] = (level, block)
                names.append(scope)
            self.names.append(names)

    def at(self, face, kind):
        level = KINDS.index(kind)
        block = self.ids[face, level]
        return self.names[level][block] if block >= 0 else None

    @instance_cache(64)
    def counterpart(self, scope):
        level, block = self.keys[scope]
        slots, groups, centers, low, high, area, normals = self.stats[level]
        extent = np.linalg.norm(high.max(0) - low.min(0))

        def match(source):
            name = self.model.meshes[groups[source]]
            twin = re.sub(r"(?<=_)[lr](?=_|$)", lambda found: "r" if found[0] == "l" else "l", name)
            if twin not in self.model.meshes:
                return None
            candidates = np.flatnonzero((groups == self.model.meshes.index(twin)) & (slots == slots[source]))
            if not len(candidates):
                return None
            sign = np.array([1, 1, -1])
            shift = [0, 0, 2*self.model.vehicle.midline]
            target = centers[source]*sign+shift
            reflected_low, reflected_high = low[source]*sign+shift, high[source]*sign+shift
            tolerance = max(extent*.001, np.linalg.norm(high[source]-low[source])*.035)
            delta = np.linalg.norm(centers[candidates]-target, axis=1)
            shape = np.maximum(abs(low[candidates]-np.minimum(reflected_low, reflected_high)),
                               abs(high[candidates]-np.maximum(reflected_low, reflected_high))).max(axis=1)
            area_ratio = area[candidates]/area[source]
            projected_normal = normals[source]*sign
            align = normals[candidates] @ projected_normal
            norm = np.linalg.norm(normals[candidates], axis=1)*np.linalg.norm(projected_normal)
            keep = ((delta <= tolerance) & (shape <= tolerance*2) & (area_ratio > .80) &
                    (area_ratio < 1.25) & (align >= .88*norm-1e-12))
            hits = candidates[keep]
            return int(hits[0]) if len(hits) == 1 else None

        other = match(block)
        if other is not None and match(other) == block:
            return self.names[level][other]
        return None
