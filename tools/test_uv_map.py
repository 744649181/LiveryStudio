"""Self-check for tools/uv_map.py: OBJ and GLB paths, two UV islands."""
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile

from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import uv_map  # noqa: E402


def build_obj(tmp):
    Image.new("RGB", (1024, 1024)).save(os.path.join(tmp, "body_c.png"))
    with open(os.path.join(tmp, "m.mtl"), "w") as fh:
        fh.write("newmtl hull\nmap_Kd body_c.png\n")
    uvs = [(0.0, 0.0), (0.25, 0.0), (0.25, 0.25), (0.0, 0.25),
           (0.5, 0.5), (0.75, 0.5), (0.75, 0.75), (0.5, 0.75)]
    lines = ["vt %f %f" % uv for uv in uvs]
    verts = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0),
             (0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1)]
    lines = ["v %f %f %f" % v for v in verts] + lines
    lines += ["usemtl hull", "g partA", "f 1/1 2/2 3/3", "f 1/1 3/3 4/4",
              "g partB", "f 5/5 6/6 7/7", "f 5/5 7/7 8/8"]
    with open(os.path.join(tmp, "m.obj"), "w") as fh:
        fh.write("\n".join(lines))
    return "m.obj"


def build_glb(tmp):
    Image.new("RGB", (1024, 1024)).save(os.path.join(tmp, "body_c.png"))
    uvs = [(0.0, 0.0), (0.25, 0.0), (0.25, 0.25), (0.0, 0.25),
           (0.5, 0.5), (0.75, 0.5), (0.75, 0.75), (0.5, 0.75)]
    idx = [0, 1, 2, 0, 2, 3, 4, 5, 6, 4, 6, 7]
    uv_bin = b"".join(struct.pack("<2f", *uv) for uv in uvs)
    idx_bin = b"".join(struct.pack("<H", i) for i in idx)
    while len(uv_bin) % 4:
        uv_bin += b"\0"
    bin_chunk = uv_bin + idx_bin
    js = {
        "asset": {"version": "2.0"},
        "buffers": [{"byteLength": len(bin_chunk)}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": len(uv_bin)},
            {"buffer": 0, "byteOffset": len(uv_bin), "byteLength": len(idx_bin)},
        ],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": len(uvs), "type": "VEC2"},
            {"bufferView": 1, "componentType": 5123, "count": len(idx), "type": "SCALAR"},
        ],
        "images": [{"uri": "body_c.png"}],
        "samplers": [{}],
        "textures": [{"source": 0, "sampler": 0}],
        "materials": [{"name": "hull",
                       "pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}}],
        "meshes": [{"name": "hull_mesh", "primitives": [
            {"attributes": {"POSITION": 0, "TEXCOORD_0": 0}, "indices": 1, "material": 0}]}],
        "nodes": [{"name": "hull", "mesh": 0}],
        "scenes": [{"nodes": [0]}],
        "scene": 0,
    }
    js_bin = json.dumps(js).encode("utf-8")
    js_bin += b" " * ((4 - len(js_bin) % 4) % 4)
    out = b""
    out += struct.pack("<II", 0x46546C67, 2) + struct.pack("<I", 12 + 8 + len(js_bin) + 8 + len(bin_chunk))
    out += struct.pack("<II", len(js_bin), 0x4E4F534A) + js_bin
    out += struct.pack("<II", len(bin_chunk), 0x004E4942) + bin_chunk
    path = os.path.join(tmp, "m.glb")
    with open(path, "wb") as fh:
        fh.write(out)
    return "m.glb"


def check(model):
    out = os.path.join(os.path.dirname(model), "out")
    subprocess.run([sys.executable, os.path.join(HERE, "uv_map.py"), model, "--out", out],
                   check=True, stdout=subprocess.DEVNULL)
    with open(os.path.join(out, "uv_map.json"), encoding="utf-8") as fh:
        data = json.load(fh)
    meshes = data["parts"]["body_c.png"]["meshes"]
    rects = sorted(i["px_bbox"] for m in meshes.values() for i in m["islands"])
    assert rects == [[0, 768, 256, 1024], [512, 256, 768, 512]], rects
    assert os.path.exists(os.path.join(out, "uv_body_c.png"))


def main():
    tmp = tempfile.mkdtemp(dir=HERE)
    try:
        check(os.path.join(tmp, build_obj(tmp)))
        check(os.path.join(tmp, build_glb(tmp)))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("uv_map self-check ok (obj + glb)")


if __name__ == "__main__":
    main()

