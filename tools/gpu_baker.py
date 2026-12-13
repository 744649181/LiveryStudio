"""GPU-accelerated UV-space 2K/4K baker and Dagor _n PBR channel synthesizer sharing WebGL2 GLSL math."""
from __future__ import annotations

import math
import re
import shutil
import sys
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageFilter

from dds_texture import open_texture, save_dds
from parametric_art import render_shape_layer, render_text_layer
from project_v3 import (
    BLEND_MODES,
    RECOLOR_MODES,
    TEXTURE_FORMATS,
    effective_scope_masks,
    flatten_render_stack,
    parse_hex_color,
    resolve_asset_image,
    resolve_scope_chain_faces,
)
from projection import CANVAS, ROOT, Model, Vehicle, camera_axes

if (ROOT / "work/studio_lib").is_dir() and str(ROOT / "work/studio_lib") not in sys.path:
    sys.path.append(str(ROOT / "work/studio_lib"))
import moderngl as gl

# Shared GLSL compositing & color functions (compatible with both Desktop GLSL 330 and WebGL2 GLSL ES 3.00)
GLSL_COMPOSITE_FUNCTIONS = """
vec3 rgb2hsl(vec3 c) {
    float maxC = max(max(c.r, c.g), c.b);
    float minC = min(min(c.r, c.g), c.b);
    float l = (maxC + minC) * 0.5;
    if (maxC == minC) return vec3(0.0, 0.0, l);
    float d = maxC - minC;
    float s = l > 0.5 ? d / max(2.0 - maxC - minC, 1e-5) : d / max(maxC + minC, 1e-5);
    float h;
    if (maxC == c.r) h = (c.g - c.b) / d + (c.g < c.b ? 6.0 : 0.0);
    else if (maxC == c.g) h = (c.b - c.r) / d + 2.0;
    else h = (c.r - c.g) / d + 4.0;
    return vec3(h / 6.0, s, l);
}

float hue2rgb(float p, float q, float t) {
    if (t < 0.0) t += 1.0;
    if (t > 1.0) t -= 1.0;
    if (t < 1.0/6.0) return p + (q - p) * 6.0 * t;
    if (t < 1.0/2.0) return q;
    if (t < 2.0/3.0) return p + (q - p) * (2.0/3.0 - t) * 6.0;
    return p;
}

vec3 hsl2rgb(vec3 hsl) {
    float h = fract(hsl.x);
    float s = clamp(hsl.y, 0.0, 1.0);
    float l = clamp(hsl.z, 0.0, 1.0);
    if (s <= 1e-5) return vec3(l);
    float q = l < 0.5 ? l * (1.0 + s) : l + s - l * s;
    float p = 2.0 * l - q;
    return vec3(hue2rgb(p, q, h + 1.0/3.0), hue2rgb(p, q, h), hue2rgb(p, q, h - 1.0/3.0));
}

float softLightChannel(float dst, float src) {
    if (src <= 0.5) {
        return dst - (1.0 - 2.0 * src) * dst * (1.0 - dst);
    }
    float d = dst <= 0.25 ? ((16.0 * dst - 12.0) * dst + 4.0) * dst : sqrt(max(dst, 0.0));
    return dst + (2.0 * src - 1.0) * (d - dst);
}

vec3 applyBlendMode(vec3 dst, vec3 src, int mode) {
    if (mode == 1) return dst * src; // multiply
    if (mode == 2) return 1.0 - (1.0 - dst) * (1.0 - src); // screen
    if (mode == 3) { // overlay
        return mix(
            2.0 * dst * src,
            1.0 - 2.0 * (1.0 - dst) * (1.0 - src),
            step(vec3(0.5), dst)
        );
    }
    if (mode == 4) { // soft_light
        return vec3(
            softLightChannel(dst.r, src.r),
            softLightChannel(dst.g, src.g),
            softLightChannel(dst.b, src.b)
        );
    }
    return src; // normal
}

vec4 compositeOver(vec4 dst, vec3 srcRgb, float srcAlpha, int blendMode, float detailFactor, float detailPreserve) {
    if (srcAlpha <= 1e-4) return dst;
    vec3 modulated = clamp(srcRgb * mix(1.0, detailFactor, detailPreserve), 0.0, 1.0);
    vec3 blended = applyBlendMode(dst.rgb, modulated, blendMode);
    float outA = srcAlpha + dst.a * (1.0 - srcAlpha);
    vec3 outRgb = (blended * srcAlpha + dst.rgb * dst.a * (1.0 - srcAlpha)) / max(outA, 1e-5);
    return vec4(clamp(outRgb, 0.0, 1.0), clamp(outA, 0.0, 1.0));
}
"""

QUAD_VERT = """#version 330
out vec2 vUv;
void main() {
    vec2 corner = vec2((gl_VertexID << 1) & 2, gl_VertexID & 2);
    vUv = corner;
    gl_Position = vec4(corner * 2.0 - 1.0, 0.0, 1.0);
}
"""

UV_GBUFFER_VERT = """#version 330
in vec3 position;
in vec3 normal;
in vec2 uv;
in float faceId;
out vec3 vWorld;
flat out vec3 vNormal;
flat out float vFaceId;
void main() {
    vWorld = position;
    vNormal = normal;
    vFaceId = faceId;
    // Flip Y because PIL/TGA row 0 is at UV v=0 top in studio's convention (OBJ UV already flipped 1-v in MeshGeometry)
    gl_Position = vec4(uv.x * 2.0 - 1.0, uv.y * 2.0 - 1.0, 0.0, 1.0);
}
"""

UV_GBUFFER_FRAG = """#version 330
in vec3 vWorld;
flat in vec3 vNormal;
flat in float vFaceId;
layout(location=0) out vec4 outWorld;
layout(location=1) out vec4 outNormal;
void main() {
    outWorld = vec4(vWorld, vFaceId);
    outNormal = vec4(normalize(vNormal), 1.0);
}
"""

UV_DILATE_FRAG = """#version 330
uniform sampler2D srcWorld;
uniform sampler2D srcNormal;
layout(location=0) out vec4 outWorld;
layout(location=1) out vec4 outNormal;
void main() {
    ivec2 size = textureSize(srcWorld, 0);
    ivec2 at = ivec2(gl_FragCoord.xy);
    vec4 w = texelFetch(srcWorld, at, 0);
    if (w.w > 0.0) {
        outWorld = w;
        outNormal = texelFetch(srcNormal, at, 0);
        return;
    }
    for (int r = 1; r <= 2; ++r) {
        for (int dy = -r; dy <= r; ++dy) {
            for (int dx = -r; dx <= r; ++dx) {
                ivec2 nb = clamp(at + ivec2(dx, dy), ivec2(0), size - 1);
                vec4 cand = texelFetch(srcWorld, nb, 0);
                if (cand.w > 0.0) {
                    outWorld = cand;
                    outNormal = texelFetch(srcNormal, nb, 0);
                    return;
                }
            }
        }
    }
    outWorld = vec4(0.0);
    outNormal = vec4(0.0);
}
"""

SHADOW_VERT = """#version 330
in vec3 position;
in float faceId;
uniform mat4 transform;
flat out float vFaceId;
void main() {
    vFaceId = faceId;
    gl_Position = transform * vec4(position, 1.0);
}
"""

SHADOW_FRAG = """#version 330
flat in float vFaceId;
out float outFace;
void main() {
    outFace = vFaceId;
}
"""

RECOLOR_BAKE_FRAG = (
    "#version 330\n"
    + GLSL_COMPOSITE_FUNCTIONS
    + """
uniform sampler2D dstCanvas;
uniform sampler2D dstPbr;
uniform sampler2D scopeMask;
uniform sampler2D baseDetail;
uniform sampler2D uvWorld;
uniform int recolorMode; // 0=solid, 1=eyedropper, 2=hsl
uniform vec3 targetColor;
uniform vec3 sampleColor;
uniform float tolerance;
uniform float strength;
uniform int preserveShading;
uniform vec3 hslShift; // (hue_deg, sat, light)
uniform float opacity;
uniform int blendMode;
uniform float detailPreserve;
uniform vec3 pbrSpec; // (smoothness, metalness, enabled)
layout(location=0) out vec4 outCanvas;
layout(location=1) out vec4 outPbr;

void main() {
    ivec2 at = ivec2(gl_FragCoord.xy);
    vec4 dst = texelFetch(dstCanvas, at, 0);
    vec4 pbr = texelFetch(dstPbr, at, 0);
    vec4 world = texelFetch(uvWorld, at, 0);
    float maskVal = texelFetch(scopeMask, at, 0).r;
    if (world.w <= 0.0 || maskVal < 0.5) {
        outCanvas = dst;
        outPbr = pbr;
        return;
    }
    float detail = texelFetch(baseDetail, at, 0).r;
    vec3 srcRgb = targetColor;
    float hitMask = 1.0;

    if (recolorMode == 0) {
        if (preserveShading != 0) {
            srcRgb = clamp(targetColor * detail, 0.0, 1.0);
        }
    } else if (recolorMode == 1) {
        vec3 diff = abs(dst.rgb - sampleColor) * 255.0;
        float maxDiff = max(diff.r, max(diff.g, diff.b));
        if (maxDiff * 100.0 > tolerance * 255.0) {
            outCanvas = dst;
            outPbr = pbr;
            return;
        }
        if (preserveShading != 0) {
            float dstLum = dot(dst.rgb, vec3(0.299, 0.587, 0.114));
            float smpLum = max(dot(sampleColor, vec3(0.299, 0.587, 0.114)), 0.08);
            srcRgb = clamp(targetColor * clamp(dstLum / smpLum, 0.35, 1.65), 0.0, 1.0);
        }
    } else if (recolorMode == 2) {
        vec3 hsl = rgb2hsl(dst.rgb);
        hsl.x = fract(hsl.x + hslShift.x / 360.0);
        hsl.y = clamp(hsl.y * (1.0 + hslShift.y) + max(0.0, hslShift.y) * 0.2 * (1.0 - hsl.y), 0.0, 1.0);
        hsl.z = clamp(hsl.z + hslShift.z * 0.5, 0.0, 1.0);
        srcRgb = hsl2rgb(hsl);
    }

    float effAlpha = clamp(strength * opacity * hitMask, 0.0, 1.0);
    float extraDetail = (recolorMode == 0 && preserveShading != 0) ? 0.0 : detailPreserve;
    outCanvas = compositeOver(dst, srcRgb, effAlpha, blendMode, detail, extraDetail);
    if (pbrSpec.z > 0.5) {
        float pbrA = clamp(effAlpha + pbr.b * (1.0 - effAlpha), 0.0, 1.0);
        vec2 pbrVal = mix(pbr.rg, pbrSpec.xy, effAlpha);
        outPbr = vec4(pbrVal, pbrA, 1.0);
    } else {
        outPbr = pbr;
    }
}
"""
)

PROJECT_BAKE_FRAG = (
    "#version 330\n"
    + GLSL_COMPOSITE_FUNCTIONS
    + """
uniform sampler2D dstCanvas;
uniform sampler2D dstPbr;
uniform sampler2D scopeMask;
uniform sampler2D baseDetail;
uniform sampler2D uvWorld;
uniform sampler2D uvNormal;
uniform sampler2D artTex;
uniform sampler2D primaryVis;
uniform sampler2D mirrorVis;

uniform mat4 primaryMatrix;
uniform mat4 mirrorMatrix;
uniform vec3 primaryDir;
uniform vec3 mirrorDir;
uniform vec2 centerPos;
uniform vec2 displaySize;
uniform float angleRad;
uniform ivec2 flips; // (flip_x, flip_y)
uniform int isTile;
uniform int isMirrored;
uniform vec4 cropBox;    // (top, right, bottom, left)
uniform vec4 featherBox; // (top, right, bottom, left)
uniform vec2 falloffCos; // (cos_end, cos_start)
uniform float opacity;
uniform int blendMode;
uniform float detailPreserve;
uniform vec3 pbrSpec;    // (smoothness, metalness, enabled)

layout(location=0) out vec4 outCanvas;
layout(location=1) out vec4 outPbr;

bool isVisible(vec2 canvasPt, float faceId, sampler2D visMap) {
    ivec2 vSize = textureSize(visMap, 0);
    vec2 scale = vec2(vSize) / vec2(1600.0, 960.0);
    vec2 scaledPt = canvasPt * scale;
    ivec2 lower = ivec2(floor(scaledPt - 0.5));
    for (int dy = 0; dy <= 1; ++dy) {
        for (int dx = 0; dx <= 1; ++dx) {
            ivec2 p = lower + ivec2(dx, dy);
            if (p.x >= 0 && p.y >= 0 && p.x < vSize.x && p.y < vSize.y) {
                if (abs(texelFetch(visMap, p, 0).r - faceId) < 0.25) return true;
            }
        }
    }
    return false;
}

vec4 sampleProjected(vec3 worldPos, vec3 worldNormal, float faceId, mat4 projMat, vec3 projDir, sampler2D visMap, bool mirroredPass) {
    vec2 canvasPt = (projMat * vec4(worldPos, 1.0)).xy;
    if (canvasPt.x < -2.0 || canvasPt.y < -2.0 || canvasPt.x > 1602.0 || canvasPt.y > 962.0) {
        return vec4(0.0);
    }
    if (!isVisible(canvasPt, faceId, visMap)) {
        return vec4(0.0);
    }

    float cosInc = abs(dot(normalize(worldNormal), normalize(projDir)));
    float normWeight = falloffCos.y > falloffCos.x + 1e-5
        ? smoothstep(falloffCos.x, falloffCos.y, cosInc)
        : (cosInc >= falloffCos.x ? 1.0 : 0.0);
    if (normWeight <= 1e-4) return vec4(0.0);

    float c = cos(angleRad);
    float s = sin(angleRad);
    vec4 sampled;
    float edgeWeight = 1.0;

    if (isTile != 0) {
        vec2 d = canvasPt - centerPos;
        vec2 rot = vec2(d.x * c - d.y * s, d.x * s + d.y * c);
        vec2 uv = rot / max(displaySize, vec2(1.0));
        if (flips.x != 0) uv.x = -uv.x;
        if (flips.y != 0) uv.y = -uv.y;
        uv = fract(uv);
        sampled = texture(artTex, vec2(uv.x, 1.0 - uv.y));
    } else {
        vec2 d = canvasPt - centerPos;
        vec2 local = vec2(d.x * c - d.y * s, d.x * s + d.y * c);
        vec2 uv = local / max(displaySize, vec2(1.0)) + 0.5;
        if (flips.x != 0) uv.x = 1.0 - uv.x;
        if (flips.y != 0) uv.y = 1.0 - uv.y;

        float left = cropBox.w;
        float right = 1.0 - cropBox.y;
        float top = cropBox.x;
        float bottom = 1.0 - cropBox.z;
        if (uv.x < left || uv.x > right || uv.y < top || uv.y > bottom) {
            return vec4(0.0);
        }
        if (featherBox.w > 1e-4) edgeWeight *= smoothstep(left, left + featherBox.w, uv.x);
        if (featherBox.y > 1e-4) edgeWeight *= smoothstep(right, right - featherBox.y, uv.x);
        if (featherBox.x > 1e-4) edgeWeight *= smoothstep(top, top + featherBox.x, uv.y);
        if (featherBox.z > 1e-4) edgeWeight *= smoothstep(bottom, bottom - featherBox.z, uv.y);

        // PIL image row 0 (top) uploaded to GL texture v=0 -> sample at uv directly!
        sampled = texture(artTex, uv);
    }
    sampled.a *= edgeWeight * normWeight;
    return sampled;
}

void main() {
    ivec2 at = ivec2(gl_FragCoord.xy);
    vec4 dst = texelFetch(dstCanvas, at, 0);
    vec4 pbr = texelFetch(dstPbr, at, 0);
    vec4 world = texelFetch(uvWorld, at, 0);
    float maskVal = texelFetch(scopeMask, at, 0).r;
    if (world.w <= 0.0 || maskVal < 0.5) {
        outCanvas = dst;
        outPbr = pbr;
        return;
    }
    vec3 normal = texelFetch(uvNormal, at, 0).xyz;
    vec4 hit = sampleProjected(world.xyz, normal, world.w, primaryMatrix, primaryDir, primaryVis, false);
    if (isMirrored != 0) {
        vec4 mir = sampleProjected(world.xyz, normal, world.w, mirrorMatrix, mirrorDir, mirrorVis, true);
        if (mir.a > hit.a) hit = mir;
    }
    float effAlpha = clamp(hit.a * opacity, 0.0, 1.0);
    if (effAlpha <= 1e-4) {
        outCanvas = dst;
        outPbr = pbr;
        return;
    }
    float detail = texelFetch(baseDetail, at, 0).r;
    outCanvas = compositeOver(dst, hit.rgb, effAlpha, blendMode, detail, detailPreserve);
    if (pbrSpec.z > 0.5) {
        float pbrA = clamp(effAlpha + pbr.b * (1.0 - effAlpha), 0.0, 1.0);
        vec2 pbrVal = mix(pbr.rg, pbrSpec.xy, effAlpha);
        outPbr = vec4(pbrVal, pbrA, 1.0);
    } else {
        outPbr = pbr;
    }
}
"""
)


def target_part_sizes(vehicle: Vehicle, bake_resolution: str = "native") -> dict[str, tuple[int, int]]:
    sizes: dict[str, tuple[int, int]] = {}
    for slot, part in enumerate(vehicle.parts):
        w, h = vehicle.size(part)
        if bake_resolution == "4k" and slot != vehicle.tiled_cutout_slot and max(w, h) >= 1024 and max(w, h) < 4096:
            scale = 4096 / max(w, h)
            sizes[part] = (round(w * scale), round(h * scale))
        else:
            sizes[part] = (w, h)
    return sizes


def _resize_channels_independent(rgba: Image.Image, size: tuple[int, int], resample: int) -> Image.Image:
    """Resize 4-channel RGBA without premultiplied-alpha zeroing (critical for WT alpha=0 templates and _n normal maps)."""
    if rgba.size == size:
        return rgba
    return Image.merge("RGBA", [ch.resize(size, resample) for ch in rgba.split()])


def compute_base_detail_map(base_rgba: Image.Image) -> np.ndarray:
    """Extract crisp panel-line, hatch-gap, and rivet micro-AO (1.0 = neutral) while suppressing weathered rust/grime mottling."""
    gray = base_rgba.convert("L")
    # Mild 1px denoise strips gritty rust/paint-chip grain before high-pass separation
    fine = gray.filter(ImageFilter.GaussianBlur(radius=1.0))
    coarse = gray.filter(ImageFilter.GaussianBlur(radius=max(3.5, min(base_rgba.size) / 360.0)))
    lum = np.asarray(fine, dtype=np.float32) / 255.0
    mean = np.asarray(coarse, dtype=np.float32) / 255.0
    raw_ratio = (lum + 0.06) / np.maximum(mean + 0.06, 0.10)
    # Deadzone suppresses low-contrast rust blotches to clean 1.0 while keeping dark panel seams & rivets crisp
    dark = np.maximum(0.0, (1.0 - raw_ratio) - 0.12) * 0.72
    bright = np.maximum(0.0, (raw_ratio - 1.0) - 0.22) * 0.16
    ratio = np.clip(1.0 - dark + bright, 0.78, 1.04)
    return ratio.astype(np.float32)


def _find_normal_map_source(vehicle: Vehicle, part: str) -> tuple[Path, str] | None:
    """Locate <part>_n.tga or <part>_nm.tga in template dir or adjacent official folder if available."""
    stem_candidates = (f"{part}_n", f"{part}_nm", f"{part}_normal")
    search_dirs = [vehicle.template, ROOT / f"template_{vehicle.blk.stem}"]
    for folder in search_dirs:
        if not folder.is_dir():
            continue
        for stem in stem_candidates:
            for ext in (".tga", ".TGA", ".dds", ".DDS"):
                cand = folder / f"{stem}{ext}"
                if cand.is_file():
                    return cand, f"{stem}.tga"
    return None


def _ensure_blk_normal_rules(blk_text: str, added_normals: dict[str, str]) -> str:
    if not added_normals:
        return blk_text
    out = blk_text.rstrip() + "\n"
    for part, normal_filename in sorted(added_normals.items()):
        pattern = rf'\bfrom\s*:\s*t\s*=\s*"{re.escape(part)}_n\*?"'
        if not re.search(pattern, out, flags=re.IGNORECASE):
            out += f'\nreplace_tex{{\n  from:t="{part}_n*"\n  to:t="{normal_filename}"\n}}\n'
    return out


class GPUBaker:
    """High-speed ModernGL UV-space compositor for vehicle-studio-3 projects."""

    def __init__(self, model: Model, context: gl.Context | None = None):
        self.model = model
        self.ctx = context or gl.create_standalone_context(require=330)
        self.ctx.gc_mode = "auto"

        self.uv_prog = self.ctx.program(vertex_shader=UV_GBUFFER_VERT, fragment_shader=UV_GBUFFER_FRAG)
        self.dilate_prog = self.ctx.program(vertex_shader=QUAD_VERT, fragment_shader=UV_DILATE_FRAG)
        self.dilate_prog["srcWorld"] = 0
        self.dilate_prog["srcNormal"] = 1
        self.dilate_quad = self.ctx.vertex_array(self.dilate_prog, [])

        self.shadow_prog = self.ctx.program(vertex_shader=SHADOW_VERT, fragment_shader=SHADOW_FRAG)
        self.recolor_prog = self.ctx.program(vertex_shader=QUAD_VERT, fragment_shader=RECOLOR_BAKE_FRAG)
        for i, u in enumerate(("dstCanvas", "dstPbr", "scopeMask", "baseDetail", "uvWorld")):
            self.recolor_prog[u] = i
        self.recolor_quad = self.ctx.vertex_array(self.recolor_prog, [])

        self.project_prog = self.ctx.program(vertex_shader=QUAD_VERT, fragment_shader=PROJECT_BAKE_FRAG)
        for i, u in enumerate(("dstCanvas", "dstPbr", "scopeMask", "baseDetail", "uvWorld",
                               "uvNormal", "artTex", "primaryVis", "mirrorVis")):
            self.project_prog[u] = i
        self.project_quad = self.ctx.vertex_array(self.project_prog, [])

        # Upload full mesh stream once for shadow visibility passes
        face_count = len(model.part)
        face_ids = np.repeat(np.arange(1, face_count + 1, dtype=np.float32)[:, None], 3, axis=1)
        shadow_stream = np.concatenate((model.xyz.astype(np.float32), face_ids[:, :, None]), axis=2)
        self.shadow_vbo = self.ctx.buffer(np.ascontiguousarray(shadow_stream).tobytes())

        low, high = model.xyz.min((0, 1)), model.xyz.max((0, 1))
        self.center = (low + high) * 0.5
        self.radius = max(float(np.linalg.norm(high - low)), 1e-4)

    def _clip_matrix(self, matrix: np.ndarray, vis_size: tuple[int, int]) -> np.ndarray:
        width, height = vis_size
        fit = min(width / CANVAS[0], height / CANVAS[1])
        screen = np.eye(4)
        screen[0, 0], screen[1, 1] = 2 * fit / width, 2 * fit / height
        screen[0, 3], screen[1, 3] = -CANVAS[0] * fit / width, -CANVAS[1] * fit / height
        screen[2, 2] = -1 / self.radius
        screen[2, 3] = (matrix[2, :3] @ self.center + matrix[2, 3]) / self.radius
        return screen @ matrix

    def _render_visibility(self, camera: Any, allowed_faces: np.ndarray, reflected: bool,
                           vis_size: tuple[int, int] = (3200, 1920)) -> tuple[gl.Texture, np.ndarray, np.ndarray]:
        matrix = self.model.matrix(camera, reflected)
        tex = self.ctx.texture(vis_size, 1, dtype="f4")
        tex.filter = (gl.NEAREST, gl.NEAREST)
        depth = self.ctx.depth_renderbuffer(vis_size)
        fbo = self.ctx.framebuffer([tex], depth)
        fbo.use()
        fbo.clear()
        self.ctx.enable_only(gl.DEPTH_TEST)
        self.ctx.depth_func = "<="
        self.shadow_prog["transform"].write(self._clip_matrix(matrix, vis_size).T.astype("f4").tobytes())

        if len(allowed_faces) == len(self.model.part):
            vao = self.ctx.vertex_array(self.shadow_prog, [(self.shadow_vbo, "3f 1f", "position", "faceId")])
            vao.render()
            vao.release()
        elif len(allowed_faces) > 0:
            face_ids = np.repeat((allowed_faces + 1).astype(np.float32)[:, None], 3, axis=1)
            sub_stream = np.concatenate((self.model.xyz[allowed_faces].astype(np.float32), face_ids[:, :, None]), axis=2)
            vbo = self.ctx.buffer(np.ascontiguousarray(sub_stream).tobytes())
            vao = self.ctx.vertex_array(self.shadow_prog, [(vbo, "3f 1f", "position", "faceId")])
            vao.render()
            vao.release()
            vbo.release()

        fbo.release()
        depth.release()
        # Forward projection axis facing the camera
        yaw, pitch = (self.model.fitted(camera)[:2] if isinstance(camera, str) else camera[:2])
        proj_dir = camera_axes(yaw, pitch)[2].copy()
        if reflected:
            proj_dir[2] *= -1.0
        return tex, matrix, proj_dir

    def _build_slot_uv_gbuffer(self, slot: int, size: tuple[int, int]) -> tuple[gl.Texture, gl.Texture]:
        faces = np.flatnonzero(self.model.part == slot)
        w_raw = self.ctx.texture(size, 4, dtype="f4")
        n_raw = self.ctx.texture(size, 4, dtype="f4")
        for t in (w_raw, n_raw):
            t.filter = (gl.NEAREST, gl.NEAREST)
        fbo = self.ctx.framebuffer([w_raw, n_raw])
        fbo.use()
        fbo.clear()
        self.ctx.enable_only(0)

        if len(faces):
            normals = np.repeat(self.model.normal[faces][:, None, :].astype(np.float32), 3, axis=1)
            fids = np.repeat((faces + 1).astype(np.float32)[:, None], 3, axis=1)[:, :, None]
            uvs = self.model.uv[faces].astype(np.float32)
            if slot == self.model.vehicle.tiled_cutout_slot:
                uvs = uvs % 1.0
            stream = np.concatenate((self.model.xyz[faces].astype(np.float32), normals, uvs, fids), axis=2)
            vbo = self.ctx.buffer(np.ascontiguousarray(stream).tobytes())
            vao = self.ctx.vertex_array(self.uv_prog, [(vbo, "3f 3f 2f 1f", "position", "normal", "uv", "faceId")])
            vao.render()
            vao.release()
            vbo.release()
        fbo.release()

        # 2px UV seam dilation into empty texels to eliminate mipmap seam bleed
        w_dil = self.ctx.texture(size, 4, dtype="f4")
        n_dil = self.ctx.texture(size, 4, dtype="f4")
        for t in (w_dil, n_dil):
            t.filter = (gl.NEAREST, gl.NEAREST)
        dfbo = self.ctx.framebuffer([w_dil, n_dil])
        dfbo.use()
        dfbo.clear()
        w_raw.use(0)
        n_raw.use(1)
        self.dilate_quad.render(vertices=3)
        dfbo.release()
        w_raw.release()
        n_raw.release()
        return w_dil, n_dil

    def _layer_art_image(self, node: dict[str, Any], project: dict[str, Any], bundle_dir: Path | None) -> Image.Image:
        kind = node["kind"]
        if kind in ("decal", "tile"):
            return resolve_asset_image(project, node["asset_id"], bundle_dir)
        if kind == "text":
            return render_text_layer(node["text_spec"])
        if kind == "shape":
            return render_shape_layer(node["shape_spec"])
        raise ValueError(f"非图像投影图层：{kind}")

    def bake_v3(self, project: dict[str, Any], skin_dir: Path, *,
                bundle_dir: Path | None = None, preview_folder: Path | None = None) -> dict[str, Image.Image]:
        vehicle = self.model.vehicle
        texture_format = project.get("texture_format", "tga")
        if texture_format not in TEXTURE_FORMATS:
            raise ValueError(f"不支持的贴图格式：{texture_format}")
        dds = texture_format != "tga"
        skin_dir.mkdir(parents=True, exist_ok=True)
        bake_res = project.get("bake_resolution", "native")
        sizes = target_part_sizes(vehicle, bake_res)
        flat_layers = flatten_render_stack(project)
        groups = project.get("groups", {})

        # Precompute per-part initial base RGBA, detail luminance, and UV G-buffers
        part_states: dict[str, dict[str, Any]] = {}
        for slot, part in enumerate(vehicle.parts):
            filename = next(name for name in vehicle.files if Path(name).stem == part)
            size = sizes[part]
            with Image.open(vehicle.template / filename) as raw_base:
                orig_rgba = _resize_channels_independent(raw_base.convert("RGBA"), size, Image.Resampling.LANCZOS)
            # Note: unpainted camo_skin_tex templates have alpha=0 everywhere; keep RGB surface detail for detail_map!
            detail_arr = compute_base_detail_map(orig_rgba)
            detail_tex = self.ctx.texture(size, 1, detail_arr.tobytes(), dtype="f4")
            detail_tex.filter = (gl.LINEAR, gl.LINEAR)

            # Working canvas starts with template RGBA (for community_base / replace_tex, alpha is 255 or mask;
            # for unpainted official camo_skin_tex where alpha==0 everywhere, fill_recolor or decals composite cleanly!
            # Wait: if an unpainted template has alpha=0 everywhere, recolor/multiply needs base RGB when community_base or solid!)
            work_rgba = orig_rgba.copy()
            if work_rgba.getchannel("A").getextrema() == (0, 0) and any(
                n["kind"] == "fill_recolor" for n in flat_layers
            ):
                # Only pixels actually painted by fill_recolor will get non-zero alpha unless base is opaque;
                # keep RGB intact so detail_arr works!
                pass

            tex_a = self.ctx.texture(size, 4, work_rgba.tobytes())
            tex_b = self.ctx.texture(size, 4)
            pbr_a = self.ctx.texture(size, 4, bytes(size[0] * size[1] * 4))
            pbr_b = self.ctx.texture(size, 4)
            for t in (tex_a, tex_b, pbr_a, pbr_b):
                t.filter = (gl.NEAREST, gl.NEAREST)
            uv_world, uv_normal = self._build_slot_uv_gbuffer(slot, size)
            part_states[part] = {
                "slot": slot,
                "filename": filename,
                "size": size,
                "orig_rgba": orig_rgba,
                "detail_tex": detail_tex,
                "uv_world": uv_world,
                "uv_normal": uv_normal,
                "canvas": [tex_a, tex_b],
                "pbr": [pbr_a, pbr_b],
                "ping": 0,
                "touched": False,
                "pbr_touched": False,
            }

        # Composite each active layer in bottom-to-top order
        for node in flat_layers:
            scope_chain = node.get("scope_chain", [])
            masks = effective_scope_masks(self.model, scope_chain, groups, sizes)
            if not masks:
                continue

            blend_idx = BLEND_MODES.index(node.get("blend_mode", "normal"))
            eff_opacity = float(node.get("effective_opacity", node.get("opacity", 1.0)))
            detail_preserve = float(node.get("detail_preserve", 0.0))
            eff_mat = node.get("effective_material", {"mode": "inherit", "smoothness": 0.42, "metalness": 0.0})
            pbr_enabled = 1.0 if eff_mat["mode"] != "inherit" else 0.0
            pbr_spec = (float(eff_mat["smoothness"]), float(eff_mat["metalness"]), pbr_enabled)

            if node["kind"] == "fill_recolor":
                cspec = node["color_spec"]
                rmode = RECOLOR_MODES.index(cspec["mode"])
                tr, tg, tb, _ = parse_hex_color(cspec["target_color"], allow_alpha=False)
                sr, sg, sb, _ = parse_hex_color(cspec["sample_color"], allow_alpha=False)
                for part, mask_bool in masks.items():
                    if not mask_bool.any():
                        continue
                    st = part_states[part]
                    cur = st["ping"]
                    nxt = 1 - cur
                    mask_tex = self.ctx.texture(st["size"], 1, (mask_bool.astype(np.uint8) * 255).tobytes())
                    mask_tex.filter = (gl.NEAREST, gl.NEAREST)
                    # Note: if base template had alpha=0 (unpainted WT camo_skin_tex) and mode is eyedropper/hsl,
                    # seed dst RGB from orig_rgba where dst.a==0 so sampling/HSL still sees the official coat!
                    fbo = self.ctx.framebuffer([st["canvas"][nxt], st["pbr"][nxt]])
                    fbo.use()
                    self.ctx.enable_only(0)
                    st["canvas"][cur].use(0)
                    st["pbr"][cur].use(1)
                    mask_tex.use(2)
                    st["detail_tex"].use(3)
                    st["uv_world"].use(4)
                    self.recolor_prog["recolorMode"] = rmode
                    self.recolor_prog["targetColor"] = (tr / 255.0, tg / 255.0, tb / 255.0)
                    self.recolor_prog["sampleColor"] = (sr / 255.0, sg / 255.0, sb / 255.0)
                    self.recolor_prog["tolerance"] = float(cspec["tolerance"])
                    self.recolor_prog["strength"] = float(cspec["strength"])
                    self.recolor_prog["preserveShading"] = 1 if cspec["preserve_shading"] else 0
                    self.recolor_prog["hslShift"] = (
                        float(cspec["hue_shift"]),
                        float(cspec["saturation"]),
                        float(cspec["lightness"]),
                    )
                    self.recolor_prog["opacity"] = eff_opacity
                    self.recolor_prog["blendMode"] = blend_idx
                    self.recolor_prog["detailPreserve"] = detail_preserve
                    self.recolor_prog["pbrSpec"] = pbr_spec
                    self.recolor_quad.render(vertices=3)
                    fbo.release()
                    mask_tex.release()
                    st["ping"] = nxt
                    st["touched"] = True
                    if pbr_enabled > 0.5:
                        st["pbr_touched"] = True
                continue

            # Projected layer: decal, tile, text, shape
            art_img = self._layer_art_image(node, project, bundle_dir)
            art_tex = self.ctx.texture(art_img.size, 4, art_img.tobytes())
            is_tile = 1 if node["kind"] == "tile" else 0
            art_tex.repeat_x = art_tex.repeat_y = bool(is_tile)
            art_tex.build_mipmaps()
            art_tex.filter = (gl.LINEAR_MIPMAP_LINEAR, gl.LINEAR)

            disp_w = float(node["width"])
            disp_h = float(node["height"]) if node.get("height") else max(1.0, round(disp_w * art_img.height / max(1, art_img.width)))
            cam = tuple(node["camera"]) if "camera" in node else node["view"]
            allowed_faces, _ = resolve_scope_chain_faces(self.model, scope_chain, groups)
            prim_vis, prim_mat, prim_dir = self._render_visibility(cam, allowed_faces, False)

            mirrored = False
            mir_vis, mir_mat, mir_dir = prim_vis, prim_mat, prim_dir
            if node.get("mirror"):
                # Determine opposite scope for visibility
                leaf_scope = scope_chain[-1] if scope_chain else ""
                if isinstance(leaf_scope, str) and leaf_scope.startswith("组合/"):
                    opp_scope = self.model.opposite(tuple(groups[leaf_scope[3:]]))
                elif isinstance(leaf_scope, list):
                    opp_scope = self.model.opposite(tuple(leaf_scope))
                else:
                    opp_scope = self.model.opposite(leaf_scope)
                if opp_scope is not None:
                    mirrored = True
                    opp_faces = self.model.scoped_faces(opp_scope)
                    opp_faces = opp_faces[self.model.part[opp_faces] >= 0]
                    mir_vis, mir_mat, mir_dir = self._render_visibility(cam, opp_faces, True)
                    # Also ensure opposite part masks are included in masks!
                    opp_masks = effective_scope_masks(self.model, [opp_scope] if opp_scope else [], groups, sizes)
                    for opart, omask in opp_masks.items():
                        masks[opart] = masks[opart] | omask if opart in masks else omask

            start_deg, end_deg = node.get("normal_falloff", [70.0, 88.0])
            cos_start = math.cos(math.radians(start_deg))
            cos_end = math.cos(math.radians(end_deg))

            for part, mask_bool in masks.items():
                if not mask_bool.any():
                    continue
                st = part_states[part]
                cur = st["ping"]
                nxt = 1 - cur
                mask_tex = self.ctx.texture(st["size"], 1, (mask_bool.astype(np.uint8) * 255).tobytes())
                mask_tex.filter = (gl.NEAREST, gl.NEAREST)
                fbo = self.ctx.framebuffer([st["canvas"][nxt], st["pbr"][nxt]])
                fbo.use()
                self.ctx.enable_only(0)
                st["canvas"][cur].use(0)
                st["pbr"][cur].use(1)
                mask_tex.use(2)
                st["detail_tex"].use(3)
                st["uv_world"].use(4)
                st["uv_normal"].use(5)
                art_tex.use(6)
                prim_vis.use(7)
                mir_vis.use(8)

                self.project_prog["primaryMatrix"].write(prim_mat.T.astype("f4").tobytes())
                self.project_prog["mirrorMatrix"].write(mir_mat.T.astype("f4").tobytes())
                self.project_prog["primaryDir"] = tuple(float(v) for v in prim_dir)
                self.project_prog["mirrorDir"] = tuple(float(v) for v in mir_dir)
                self.project_prog["centerPos"] = (float(node["x"]), float(node["y"]))
                self.project_prog["displaySize"] = (disp_w, disp_h)
                self.project_prog["angleRad"] = math.radians(float(node.get("angle", 0.0)))
                self.project_prog["flips"] = (1 if node.get("flip_x") else 0, 1 if node.get("flip_y") else 0)
                self.project_prog["isTile"] = is_tile
                self.project_prog["isMirrored"] = 1 if mirrored else 0
                self.project_prog["cropBox"] = tuple(float(v) for v in node.get("crop", [0, 0, 0, 0]))
                self.project_prog["featherBox"] = tuple(float(v) for v in node.get("feather", [0, 0, 0, 0]))
                self.project_prog["falloffCos"] = (cos_end, cos_start)
                self.project_prog["opacity"] = eff_opacity
                self.project_prog["blendMode"] = blend_idx
                self.project_prog["detailPreserve"] = detail_preserve
                self.project_prog["pbrSpec"] = pbr_spec

                self.project_quad.render(vertices=3)
                fbo.release()
                mask_tex.release()
                st["ping"] = nxt
                st["touched"] = True
                if pbr_enabled > 0.5:
                    st["pbr_touched"] = True

            art_tex.release()
            prim_vis.release()
            if mir_vis is not prim_vis:
                mir_vis.release()

        # The template stays in TGA. Only change filenames in the baked output.
        proof_overlays: dict[str, Image.Image] = {}
        added_normals: dict[str, str] = {}

        for filename in vehicle.files:
            part = Path(filename).stem
            output = skin_dir / (f"{part}.dds" if dds else filename)
            if part not in part_states:
                if filename in added_normals.values():
                    continue
                if dds:
                    with Image.open(vehicle.template / filename) as extra:
                        save_dds(extra, output)
                else:
                    shutil.copyfile(vehicle.template / filename, output)
                continue

            st = part_states[part]
            size = st["size"]
            cur = st["ping"]
            if st["touched"]:
                raw_out = st["canvas"][cur].read(alignment=1)
                result_img = Image.frombytes("RGBA", size, raw_out)
                orig_rgba = st["orig_rgba"]
                if part in vehicle.replace_parts:
                    # Preserve game's exact transparency / camo alpha channel
                    merged = Image.composite(result_img, orig_rgba, result_img.getchannel("A"))
                    merged.putalpha(orig_rgba.getchannel("A"))
                elif orig_rgba.getchannel("A").getextrema() == (0, 0):
                    # Official camo_skin_tex template where alpha=0 means "show stock game paint":
                    # keep painted pixels' alpha, and composite RGB over stock RGB where semi-transparent!
                    bg_opaque = orig_rgba.copy()
                    bg_opaque.putalpha(255)
                    rgb_merged = Image.alpha_composite(bg_opaque, result_img)
                    rgb_merged.putalpha(result_img.getchannel("A"))
                    merged = rgb_merged
                else:
                    merged = Image.alpha_composite(orig_rgba, result_img)
                if preview_folder is not None:
                    result_img.save(preview_folder / f"{part}.png")
            else:
                merged = st["orig_rgba"]
            if dds:
                save_dds(merged, output, dxt5=texture_format == "dds_dxt5")
            elif st["touched"] or size != vehicle.size(part):
                merged.save(output)
            else:
                shutil.copyfile(vehicle.template / filename, output)

            with open_texture(output) as saved:
                proof_overlays[part] = vehicle.proof_texture(part, saved)
                # For camo_skin_tex proof where stock RGB has alpha=0 in unpainted regions, blend over stock RGB for realistic WYSIWYG proof!
                if saved.mode == "RGBA" and part not in vehicle.replace_parts:
                    stock_opaque = st["orig_rgba"].copy()
                    stock_opaque.putalpha(255)
                    proof_overlays[part] = Image.alpha_composite(stock_opaque, saved.convert("RGBA"))

            # Synthesize Dagor _n normal map R (smoothness) and B (metalness) channels while preserving G/A normals
            if st["pbr_touched"]:
                normal_src = _find_normal_map_source(vehicle, part)
                if normal_src is not None:
                    n_path, n_out_name = normal_src
                    pbr_bytes = st["pbr"][cur].read(alignment=1)
                    pbr_arr = np.frombuffer(pbr_bytes, dtype=np.uint8).reshape((size[1], size[0], 4))
                    cov = pbr_arr[:, :, 2:3].astype(np.float32) / 255.0
                    if (cov > 0.005).any():
                        with open_texture(n_path) as raw_n:
                            n_rgba = _resize_channels_independent(raw_n.convert("RGBA"), size, Image.Resampling.BILINEAR)
                        n_arr = np.asarray(n_rgba, dtype=np.float32).copy()
                        # Channel 0 (R) = Smoothness, Channel 2 (B) = Metalness; Channels 1 (G) & 3 (A) = Normal Y/X untouched!
                        n_arr[:, :, 0:1] = n_arr[:, :, 0:1] * (1.0 - cov) + pbr_arr[:, :, 0:1].astype(np.float32) * cov
                        n_arr[:, :, 2:3] = n_arr[:, :, 2:3] * (1.0 - cov) + pbr_arr[:, :, 2:3][:, :, :1] * 0.0 + pbr_arr[:, :, 1:2].astype(np.float32) * cov
                        normal = Image.fromarray(np.rint(n_arr).clip(0, 255).astype(np.uint8), "RGBA")
                        normal.save((skin_dir / n_out_name).with_suffix(".dds" if dds else ".tga"))
                        added_normals[part] = n_out_name

            # Release GPU textures for this part
            st["detail_tex"].release()
            st["uv_world"].release()
            st["uv_normal"].release()
            for t in (*st["canvas"], *st["pbr"]):
                t.release()

        # Vehicle.files already includes all template targets, even non-paintable maps.
        blk_text = vehicle.blk.read_text(encoding="utf-8-sig")
        final_blk = _ensure_blk_normal_rules(blk_text, added_normals)
        if dds:
            final_blk = re.sub(r'(\bto\s*:\s*t\s*=\s*"[^"\r\n]+)\.tga"', r'\1.dds"', final_blk, flags=re.IGNORECASE)
        (skin_dir / vehicle.blk.name).write_text(final_blk, encoding="utf-8")

        return proof_overlays


def sample_template_color(model: Model, part: str, u: float, v: float) -> dict[str, Any]:
    """Sample exact underlying base template RGB at UV (u, v) for the 3D/UV Eyedropper tool."""
    if part not in model.vehicle.parts:
        raise ValueError(f"未知的材质槽：{part}")
    filename = next(name for name in model.vehicle.files if Path(name).stem == part)
    with Image.open(model.vehicle.template / filename) as img:
        rgba = img.convert("RGBA")
        w, h = rgba.size
        px = int(np.clip(math.floor((u % 1.0) * w), 0, w - 1))
        py = int(np.clip(math.floor((v % 1.0) * h), 0, h - 1))
        r, g, b, a = rgba.getpixel((px, py))
    return {
        "part": part,
        "uv": [round(float(u), 5), round(float(v), 5)],
        "pixel": [px, py],
        "rgb": [r, g, b],
        "hex": f"#{r:02X}{g:02X}{b:02X}",
        "alpha": a,
    }


def preview_eyedropper_stats(model: Model, scope_chain: list[Any], groups: dict[str, Any],
                             sample_hex: str, tolerance: float) -> dict[str, Any]:
    """Compute exact matched vs writable texel counts across the scoped panels (per 2026-11-30 acceptance spec)."""
    sr, sg, sb, _ = parse_hex_color(sample_hex, allow_alpha=False)
    sampled_rgb = np.array([sr, sg, sb], dtype=np.int16)
    masks = effective_scope_masks(model, scope_chain, groups)
    total_writable = 0
    total_matched = 0
    by_part: dict[str, dict[str, int]] = {}
    for part, writable in masks.items():
        w_count = int(np.count_nonzero(writable))
        if w_count == 0:
            continue
        filename = next(name for name in model.vehicle.files if Path(name).stem == part)
        with Image.open(model.vehicle.template / filename) as img:
            rgb = np.asarray(img.convert("RGB"), dtype=np.int16)
        distance = np.abs(rgb - sampled_rgb).max(axis=2)
        matched = writable & (distance * 100 <= tolerance * 255)
        m_count = int(np.count_nonzero(matched))
        total_writable += w_count
        total_matched += m_count
        by_part[part] = {"writable_texels": w_count, "matched_texels": m_count}
    return {
        "sample_color": f"#{sr:02X}{sg:02X}{sb:02X}",
        "tolerance": tolerance,
        "writable_texels": total_writable,
        "matched_texels": total_matched,
        "parts": by_part,
    }
