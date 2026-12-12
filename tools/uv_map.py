"""Extract a precise UV <-> part map from an exported War Thunder model.

Reads an exported .obj (+ .mtl) or .glb, groups triangles by mesh and
material, splits each material's UV into connected islands, and reports
each island's rectangle in texture pixels. Also writes a PNG per texture
with the island outlines drawn, so art can be placed by rect instead of
by guesswork.

    python tools/uv_map.py <model.obj|model.glb> [--out DIR]
"""
import argparse
import json
import os
import struct
import sys
from collections import defaultdict

from PIL import Image, ImageDraw


# ---------------------------------------------------------------- textures
def image_size(path):
    """Texture pixel size from PNG / DDS / TGA headers."""
    with open(path, "rb") as fh:
        head = fh.read(24)
    if head[:8] == b"\x89PNG\r\n\x1a\n":
        return struct.unpack(">II", head[16:24])
    if head[:4] == b"DDS ":
        h, w = struct.unpack("<II", head[12:20])
        return w, h
    w = struct.unpack("<H", head[12:14])[0]
    h = struct.unpack("<H", head[14:16])[0]
    return w, h


def find_texture(name, roots):
    """Resolve a texture reference to a file next to the model."""
    base = os.path.basename(name.replace("\\", "/")).strip('"')
    for root in roots:
        for dirpath, _dirs, files in os.walk(root):
            if base in files:
                return os.path.join(dirpath, base)
    return None


# ------------------------------------------------------------------- model
def load_obj(path, studio=False):
    """-> (meshes, materials). meshes: {name: [(material, tri)]}, tri: [(uv, pos)]."""
    verts, uvs = [], []
    materials, meshes = {}, {}
    cur_mesh, cur_mat = "default", None
    obj_dir = os.path.dirname(os.path.abspath(path))
    roots = [obj_dir]
    libraries = []

    def idx(token, pool):
        i = int(token)
        return i - 1 if i > 0 else len(pool) + i

    with open(path, "r", encoding="utf-8", errors="ignore") as fh:
        for line in fh:
            if line.startswith("v "):
                verts.append(tuple(float(x) for x in line.split()[1:4]))
            elif line.startswith("vt "):
                uvs.append(tuple(float(x) for x in line.split()[1:3]))
            elif line.startswith("usemtl "):
                cur_mat = line.split(None, 1)[1].strip()
            elif line.startswith("mtllib "):
                libraries.append(os.path.join(obj_dir, line.split(None, 1)[1].strip().strip('"')))
            elif line.startswith(("o ", "g ")):
                cur_mesh = line.split(None, 1)[1].strip()
            elif line.startswith("f "):
                parts = line.split()[1:]
                vidx, tidx = [], []
                for p in parts:
                    bits = p.split("/")
                    vidx.append(idx(bits[0], verts) if bits[0] else None)
                    tidx.append(idx(bits[1], uvs) if len(bits) > 1 and bits[1] else None)
                if len(vidx) < 3 or None in vidx or None in tidx:
                    continue
                if max(vidx) >= len(verts) or max(tidx) >= len(uvs):
                    continue
                tri = [(uvs[t], verts[v]) for t, v in zip(tidx, vidx)]
                meshes.setdefault(cur_mesh, []).append((cur_mat, tri))

    mtl = os.path.join(obj_dir, os.path.splitext(os.path.basename(path))[0] + ".mtl")
    if not os.path.exists(mtl) and os.path.isdir(obj_dir):
        cands = [f for f in os.listdir(obj_dir) if f.lower().endswith(".mtl")]
        mtl = os.path.join(obj_dir, cands[0]) if cands else mtl
    for mtl in libraries or [mtl]:
        if not os.path.isfile(mtl):
            continue
        with open(mtl, "r", encoding="utf-8", errors="ignore") as fh:
            name = None
            for line in fh:
                line = line.strip()
                if line.startswith("newmtl "):
                    name = line.split(None, 1)[1].strip()
                elif line.startswith("map_Kd ") and name:
                    texture = line.split(None, 1)[1].strip().strip('"')
                    materials[name] = find_texture(texture, roots)
                    if studio and not materials[name]:
                        materials[name] = os.path.join(os.path.dirname(mtl), texture)
    return meshes, materials


def load_glb(path, studio=False):
    """-> (meshes, materials) from a binary glTF."""
    with open(path, "rb") as fh:
        blob = fh.read()
    if len(blob) < 20 or blob[:4] != b"glTF":
        raise ValueError("not a GLB: " + path)
    off, js, bin_chunk = 12, None, b""
    while off < len(blob):
        if off + 8 > len(blob):
            raise ValueError("GLB 数据块头不完整")
        length, ctype = struct.unpack("<II", blob[off:off + 8])
        if off + 8 + length > len(blob):
            raise ValueError("GLB 数据块不完整")
        data = blob[off + 8:off + 8 + length]
        if ctype == 0x4E4F534A:
            js = json.loads(data.decode("utf-8"))
        elif ctype == 0x004E4942:
            bin_chunk = data
        off += 8 + length + 4 * (length % 4)

    if not isinstance(js, dict) or not bin_chunk:
        raise ValueError("GLB 缺少模型描述或内嵌顶点数据")
    if studio:
        nodes = js.get("nodes", [])
        used = [node["mesh"] for node in nodes if "mesh" in node]
        identity = {"translation": [0, 0, 0], "rotation": [0, 0, 0, 1], "scale": [1, 1, 1],
                    "matrix": [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]}
        if (any("skin" in node or any(node.get(key, value) != value for key, value in identity.items())
                for node in nodes)
                or len(used) != len(set(used)) or any("sparse" in acc for acc in js["accessors"])
                or any(prim.get("mode", 4) != 4 for mesh in js["meshes"] for prim in mesh["primitives"])):
            raise ValueError("请导出已应用节点变换、无实例的三角化白模 GLB，或选择解包 OBJ")

    def accessor(i):
        acc = js["accessors"][i]
        n = acc["count"]
        fmt = {5126: "f", 5123: "H", 5125: "I", 5121: "B"}[acc["componentType"]]
        size = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}[acc["type"]]
        bv = js["bufferViews"][acc["bufferView"]]
        base = bv.get("byteOffset", 0) + acc.get("byteOffset", 0)
        stride = bv.get("byteStride") or size * struct.calcsize(fmt)
        out = []
        for k in range(n):
            vals = struct.unpack_from("<" + fmt * size, bin_chunk, base + k * stride)
            out.append(vals[0] if size == 1 else vals)
        return out, size

    meshes, materials = {}, {}
    mesh_names = {}
    for ni, node in enumerate(js.get("nodes", [])):
        if "mesh" in node:
            mesh_names.setdefault(node["mesh"], []).append(node.get("name", "node%d" % ni))
    for mi, mesh in enumerate(js.get("meshes", [])):
        name = mesh.get("name") or (mesh_names.get(mi) or ["mesh%d" % mi])[0]
        for prim in mesh.get("primitives", []):
            if "TEXCOORD_0" not in prim.get("attributes", {}):
                continue
            uvs, _ = accessor(prim["attributes"]["TEXCOORD_0"])
            if "POSITION" in prim.get("attributes", {}):
                poss, _ = accessor(prim["attributes"]["POSITION"])
            else:
                poss = [(0.0, 0.0, 0.0)] * len(uvs)
            if "indices" in prim:
                idxs, _ = accessor(prim["indices"])
            else:
                idxs = list(range(len(uvs)))
            mat = js.get("materials", [])[prim["material"]] if "material" in prim else None
            mat_name = mat.get("name") if mat else None
            tris = []
            for k in range(0, len(idxs) - 2, 3):
                pick = [idxs[k], idxs[k + 1], idxs[k + 2]]
                if all(i < len(uvs) for i in pick):
                    tris.append([(uvs[i], tuple(poss[i][:3]) + (0.0,) * (3 - len(poss[i][:3])))
                                 for i in pick])
            for tri in tris:
                meshes.setdefault(name, []).append((mat_name, tri))

    images = js.get("images", [])
    for mat in js.get("materials", []):
        idx = mat.get("pbrMetallicRoughness", {}).get("baseColorTexture", {}).get("index")
        if idx is None:
            continue
        src = js.get("textures", [])[idx].get("source")
        if src is None:
            continue
        uri = images[src].get("uri")
        if uri:
            materials[mat.get("name")] = os.path.join(
                os.path.dirname(os.path.abspath(path)), uri.replace("%20", " "))
    return meshes, materials


# ------------------------------------------------------------------ islands
def islands(tris):
    """Split UV triangles into connected islands (shared edges)."""
    parent = list(range(len(tris)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    edge_map = defaultdict(list)
    for ti, tri in enumerate(tris):
        for a, b in ((0, 1), (1, 2), (2, 0)):
            key = tuple(sorted(((round(tri[a][0][0], 5), round(tri[a][0][1], 5)),
                                (round(tri[b][0][0], 5), round(tri[b][0][1], 5)))))
            edge_map[key].append(ti)
    for group in edge_map.values():
        for other in group[1:]:
            union(group[0], other)

    buckets = defaultdict(list)
    for ti in range(len(tris)):
        buckets[find(ti)].append(ti)

    out = []
    for group in buckets.values():
        xs = [t[0][0] for ti in group for t in tris[ti]]
        ys = [t[0][1] for ti in group for t in tris[ti]]
        area = 0.0
        world_area = 0.0
        normal = [0.0, 0.0, 0.0]
        centroid = [0.0, 0.0, 0.0]
        for ti in group:
            (x0, y0), (x1, y1), (x2, y2) = (t[0] for t in tris[ti])
            area += abs((x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0)) / 2.0
            p0, p1, p2 = (t[1] for t in tris[ti])
            ux, uy, uz = p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]
            vx, vy, vz = p2[0] - p0[0], p2[1] - p0[1], p2[2] - p0[2]
            nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
            mag = (nx * nx + ny * ny + nz * nz) ** 0.5
            if mag:
                world_area += mag / 2.0
                normal = [normal[0] + nx, normal[1] + ny, normal[2] + nz]
            for p in (p0, p1, p2):
                centroid[0] += p[0]
                centroid[1] += p[1]
                centroid[2] += p[2]
        npts = 3 * len(group)
        centroid = [round(c / npts, 4) for c in centroid]
        nlen = (normal[0] ** 2 + normal[1] ** 2 + normal[2] ** 2) ** 0.5
        normal = [round(c / nlen, 3) for c in normal] if nlen else [0.0, 0.0, 0.0]
        out.append({"uv_bbox": [min(xs), min(ys), max(xs), max(ys)],
                    "tris": len(group), "area": round(area, 8),
                    "world_area": round(world_area, 4),
                    "centroid": centroid, "normal": normal,
                    "tri_idx": group})
    out.sort(key=lambda i: -i["area"])
    return out


"""Dagor export axes: +x = front (gun points +x), y = up, z = left/right."""
FACE_NAMES = [("y+", "顶面"), ("y-", "底面"), ("z-", "左侧面"), ("z+", "右侧面"),
               ("x+", "前向面"), ("x-", "后向面")]


def face_label(normal):
    """Coarse surface label from the island normal (model axes, y up)."""
    order = sorted(range(3), key=lambda i: -abs(normal[i]))
    axis = "xyz"[order[0]]
    sign = "+" if normal[order[0]] >= 0 else "-"
    for key, label in FACE_NAMES:
        if key == axis + sign:
            return label
    return "斜面"


# -------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("model")
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    ap.add_argument("--out", default=os.path.join(root, "preview", "uv_map"))
    ap.add_argument("--atlas", default=None,
                    help="folder with the game's original .tga atlases, for overlay")
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)

    meshes, materials = (load_glb(args.model) if args.model.lower().endswith(".glb")
                          else load_obj(args.model))
    grouped = defaultdict(list)
    for mname, parts in meshes.items():
        for mat, tri in parts:
            if tri:
                grouped[(mat or mname, mname)].append(tri)

    tex_of = {}
    for (mat, _mname) in grouped:
        f = materials.get(mat) or materials.get(mat.replace("_c", ""))
        if f is None:
            for k, v in materials.items():
                if k and (k in mat or mat in k):
                    f = v
                    break
        tex_of[mat] = f

    sizes = {}
    for f in tex_of.values():
        if f and os.path.exists(f) and f not in sizes:
            sizes[f] = image_size(f)

    report = {"model": os.path.abspath(args.model), "textures": {}, "parts": {}}
    for f, s in sizes.items():
        report["textures"][os.path.basename(f)] = {"file": os.path.abspath(f), "size": list(s)}

    by_tex = defaultdict(lambda: defaultdict(list))
    for (mat, mname), tris in grouped.items():
        f = tex_of[mat]
        key = os.path.basename(f) if f else "(no texture) " + mat
        by_tex[key][mname].extend(tris)

    for tex, per_mesh in by_tex.items():
        size = sizes.get(next((f for f in sizes if os.path.basename(f) == tex), None), (2048, 2048))
        W, H = size
        entry = report["parts"].setdefault(tex, {"size": [W, H], "meshes": {}})
        for mname, tris in per_mesh.items():
            isl = islands(tris)
            for i in isl:
                u0, v0, u1, v1 = i["uv_bbox"]
                i["px_bbox"] = [round(u0 * W), round((1 - v1) * H),
                                round(u1 * W), round((1 - v0) * H)]
                i["face"] = face_label(i["normal"])
            entry["meshes"][mname] = {"islands": isl, "tris": len(tris)}

    out_json = os.path.join(args.out, "uv_map.json")
    with open(out_json, "w", encoding="utf-8") as fh:
        slim = {"model": report["model"], "textures": report["textures"], "parts": {}}
        for tex, entry in report["parts"].items():
            slim["parts"][tex] = {"size": entry["size"], "meshes": {}}
            for mname, m in entry["meshes"].items():
                slim["parts"][tex]["meshes"][mname] = {
                    "tris": m["tris"],
                    "islands": [{k: v for k, v in i.items() if k != "tri_idx"}
                                for i in m["islands"]]}
        json.dump(slim, fh, indent=2, ensure_ascii=False)
    print("wrote", out_json)

    palette = [(255, 60, 60), (60, 200, 255), (255, 220, 60), (120, 255, 120),
               (255, 120, 255), (255, 150, 40), (160, 120, 255), (60, 255, 200)]
    for tex, per_mesh in by_tex.items():
        W, H = sizes.get(next((f for f in sizes if os.path.basename(f) == tex), None), (2048, 2048))
        img = Image.new("RGB", (W, H), (25, 25, 25))
        d = ImageDraw.Draw(img)
        for mi, (mname, tris) in enumerate(sorted(per_mesh.items())):
            col = palette[mi % len(palette)]
            for tri in tris:
                pts = [(round(t[0][0] * W), round((1 - t[0][1]) * H)) for t in tri]
                d.polygon(pts, outline=col)
        png = os.path.join(args.out, "uv_" + os.path.splitext(os.path.basename(tex))[0] + ".png")
        img.save(png)
        print("wrote", png)

    for tex, entry in report["parts"].items():
        print("\n==", tex, entry["size"])
        for mname, m in entry["meshes"].items():
            print("  ", mname, "tris", m["tris"], "islands", len(m["islands"]))

    # biggest paintable surfaces, per texture
    for tex, entry in report["parts"].items():
        rows = []
        for mname, m in entry["meshes"].items():
            for i in m["islands"]:
                rows.append((i["world_area"], mname, i))
        rows.sort(key=lambda r: -r[0])
        print("\n---- top surfaces:", tex)
        for rank, (wa, mname, i) in enumerate(rows[:15], 1):
            print("  #%d %-14s %-6s px %s area %.2f" % (rank, mname, i["face"],
                                                      i["px_bbox"], wa))

    if args.atlas:
        overlay(report, args.atlas, args.out)


def overlay(report, atlas_dir, out_dir):
    """Draw island outlines on the game's own atlas so the rects can be trusted."""
    atlas_dir = os.path.abspath(atlas_dir)
    palette = [(255, 60, 60), (60, 200, 255), (255, 220, 60), (120, 255, 120),
               (255, 120, 255), (255, 150, 40), (160, 120, 255), (60, 255, 200)]
    for tex, entry in report["parts"].items():
        stem = os.path.splitext(os.path.basename(tex))[0].split("_c__")[0]
        cand = [f for f in os.listdir(atlas_dir)
                if f.lower().startswith(stem) and f.lower().endswith(".tga")]
        if not cand:
            continue
        base = Image.open(os.path.join(atlas_dir, cand[0])).convert("RGB")
        d = ImageDraw.Draw(base, "RGBA")
        W, H = base.size
        rows = []
        for mname, m in entry["meshes"].items():
            for i in m["islands"]:
                rows.append((i["world_area"], mname, i))
        rows.sort(key=lambda r: -r[0])
        for rank, (wa, mname, i) in enumerate(rows[:40], 1):
            col = palette[rank % len(palette)]
            d.rectangle(i["px_bbox"], fill=col + (70,), outline=col + (255,), width=3)
            x0, y0, x1, y1 = i["px_bbox"]
            d.text((x0 + 4, y0 + 4), "#%d" % rank, fill=(255, 255, 0),
                   stroke_width=2, stroke_fill=(0, 0, 0))
        png = os.path.join(out_dir, "atlas_" + os.path.splitext(cand[0])[0] + "_overlay.png")
        base.save(png)
        print("wrote", png)


if __name__ == "__main__":
    sys.exit(main())





