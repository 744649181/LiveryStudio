import { api, engineUrl } from '../api/client';
import { flattenRenderStack, type HoveredSurface } from '../store/useWorkbenchStore';
import type { LayerNode, ProjectV3, VehicleMeta } from '../types';

const CANVAS_W = 1600;
const CANVAS_H = 960;

const PALETTE_RGB = [
  [73, 173, 153],
  [237, 161, 86],
  [129, 154, 214],
  [215, 122, 145],
  [158, 193, 109],
  [173, 134, 209],
  [105, 187, 211],
  [218, 197, 107],
  [92, 147, 199],
  [212, 148, 107],
  [114, 199, 165],
  [210, 137, 187],
].map(([r, g, b]) => [r / 255, g / 255, b / 255]);

const BLEND_INDEX: Record<string, number> = {
  normal: 0,
  multiply: 1,
  screen: 2,
  overlay: 3,
  soft_light: 4,
};

const RECOLOR_INDEX: Record<string, number> = {
  solid: 0,
  eyedropper: 1,
  hsl: 2,
};

export function cameraAxes(yawDeg: number, pitchDeg: number): [number[], number[], number[]] {
  const yaw = (yawDeg * Math.PI) / 180;
  const pitch = (pitchDeg * Math.PI) / 180;
  const right = [Math.cos(yaw), 0, -Math.sin(yaw)];
  const dir = [Math.sin(yaw) * Math.cos(pitch), Math.sin(pitch), Math.cos(yaw) * Math.cos(pitch)];
  // cross(dir, right) negated to match projection.py: -np.cross(direction, right)
  const cx = dir[1] * right[2] - dir[2] * right[1];
  const cy = dir[2] * right[0] - dir[0] * right[2];
  const cz = dir[0] * right[1] - dir[1] * right[0];
  return [right, [-cx, -cy, -cz], dir];
}

export function buildModelMatrix(
  cam: [number, number, number, number, number, number],
  reflected = false,
  midline = 0
): Float32Array {
  const [yaw, pitch, cx, cy, cz, scale] = cam;
  const [r, u, d] = cameraAxes(yaw, pitch);
  const rx = r[0] * scale,
    ry = r[1] * scale,
    rz = r[2] * scale;
  const ux = u[0] * scale,
    uy = u[1] * scale,
    uz = u[2] * scale;
  const tx = -(rx * cx + ry * cy + rz * cz) + CANVAS_W * 0.5;
  const ty = -(ux * cx + uy * cy + uz * cz) + CANVAS_H * 0.5;
  const tz = -(d[0] * cx + d[1] * cy + d[2] * cz);

  // Row-major 4x4 first (matching projection.py), then transpose to WebGL column-major
  const row = [
    [rx, ry, rz, tx],
    [ux, uy, uz, ty],
    [d[0], d[1], d[2], tz],
    [0, 0, 0, 1],
  ];
  if (reflected) {
    for (let i = 0; i < 4; i++) {
      row[i][3] += 2 * midline * row[i][2];
      row[i][2] *= -1;
    }
  }
  const col = new Float32Array(16);
  for (let rIdx = 0; rIdx < 4; rIdx++) {
    for (let cIdx = 0; cIdx < 4; cIdx++) {
      col[cIdx * 4 + rIdx] = row[rIdx][cIdx];
    }
  }
  return col;
}

export function buildClipMatrix(
  modelMatColMajor: Float32Array,
  viewportW: number,
  viewportH: number,
  bboxCenter: [number, number, number],
  bboxRadius: number
): Float32Array {
  const fit = Math.min(viewportW / CANVAS_W, viewportH / CANVAS_H);
  const sx = (2 * fit) / viewportW;
  // Flip Y from canvas Y-down (0 top .. 960 bottom) to WebGL NDC (+1 top .. -1 bottom)
  const sy = (-2 * fit) / viewportH;
  const ox = (-CANVAS_W * fit) / viewportW;
  const oy = (CANVAS_H * fit) / viewportH;
  const sz = -1 / Math.max(bboxRadius, 1e-4);
  const m20 = modelMatColMajor[2],
    m21 = modelMatColMajor[6],
    m22 = modelMatColMajor[10],
    m23 = modelMatColMajor[14];
  const oz = (m20 * bboxCenter[0] + m21 * bboxCenter[1] + m22 * bboxCenter[2] + m23) / Math.max(bboxRadius, 1e-4);

  const screen = new Float32Array([
    sx, 0, 0, 0,
    0, sy, 0, 0,
    0, 0, sz, 0,
    ox, oy, oz, 1,
  ]);
  return multiplyColMajor(screen, modelMatColMajor);
}

function multiplyColMajor(a: Float32Array, b: Float32Array): Float32Array {
  const out = new Float32Array(16);
  for (let col = 0; col < 4; col++) {
    for (let row = 0; row < 4; row++) {
      out[col * 4 + row] =
        a[0 * 4 + row] * b[col * 4 + 0] +
        a[1 * 4 + row] * b[col * 4 + 1] +
        a[2 * 4 + row] * b[col * 4 + 2] +
        a[3 * 4 + row] * b[col * 4 + 3];
    }
  }
  return out;
}

function hexToRgb01(hex: string): [number, number, number] {
  const clean = hex.replace('#', '');
  const full =
    clean.length === 3
      ? clean
          .split('')
          .map((c) => c + c)
          .join('')
      : clean.slice(0, 6);
  const num = parseInt(full || 'ffffff', 16);
  return [((num >> 16) & 255) / 255, ((num >> 8) & 255) / 255, (num & 255) / 255];
}

const GLSL_SHARED = `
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
    if (src <= 0.5) return dst - (1.0 - 2.0 * src) * dst * (1.0 - dst);
    float d = dst <= 0.25 ? ((16.0 * dst - 12.0) * dst + 4.0) * dst : sqrt(max(dst, 0.0));
    return dst + (2.0 * src - 1.0) * (d - dst);
}
vec3 applyBlendMode(vec3 dst, vec3 src, int mode) {
    if (mode == 1) return dst * src;
    if (mode == 2) return 1.0 - (1.0 - dst) * (1.0 - src);
    if (mode == 3) return mix(2.0 * dst * src, 1.0 - 2.0 * (1.0 - dst) * (1.0 - src), step(vec3(0.5), dst));
    if (mode == 4) return vec3(softLightChannel(dst.r, src.r), softLightChannel(dst.g, src.g), softLightChannel(dst.b, src.b));
    return src;
}
vec4 compositeOver(vec4 dst, vec3 srcRgb, float srcAlpha, int blendMode, float detailFactor, float detailPreserve) {
    if (srcAlpha <= 1e-4) return dst;
    vec3 modulated = clamp(srcRgb * mix(1.0, detailFactor, detailPreserve), 0.0, 1.0);
    vec3 blended = applyBlendMode(dst.rgb, modulated, blendMode);
    float outA = srcAlpha + dst.a * (1.0 - srcAlpha);
    vec3 outRgb = (blended * srcAlpha + dst.rgb * dst.a * (1.0 - srcAlpha)) / max(outA, 1e-5);
    return vec4(clamp(outRgb, 0.0, 1.0), clamp(outA, 0.0, 1.0));
}
`;

const BASE_VERT = `#version 300 es
precision highp float;
layout(location=0) in vec3 aPos;
layout(location=1) in vec3 aNormal;
layout(location=2) in vec2 aUv;
layout(location=3) in vec3 aMeta; // (slot, meshGroup, faceId+1)
layout(location=4) in vec2 aBlocks; // (panelId, islandId)
layout(location=5) in float aScopeFlag; // 1.0 in active scope, 0.0 out

uniform mat4 uClipMatrix;
uniform vec4 uUvFrame; // (scaleX, scaleY, offX, offY), scaleX > 0 => 2D UV mode
uniform int uUvTargetSlot;
uniform int uIsolateScope;

out vec3 vWorld;
flat out vec3 vNormal;
out vec2 vUv;
flat out int vSlot;
flat out float vFaceId;
flat out ivec2 vBlocks;
flat out float vScoped;

void main() {
    vWorld = aPos;
    vNormal = aNormal;
    vUv = aUv;
    vSlot = int(floor(aMeta.x + 0.5));
    vFaceId = aMeta.z;
    vBlocks = ivec2(floor(aBlocks + 0.5));
    vScoped = aScopeFlag;

    if (uIsolateScope != 0 && aScopeFlag < 0.5) {
        gl_Position = vec4(3.0, 3.0, 3.0, 1.0);
        return;
    }
    if (uUvFrame.x > 0.0) {
        if (vSlot != uUvTargetSlot) {
            gl_Position = vec4(3.0, 3.0, 3.0, 1.0);
            return;
        }
        vec2 flippedUv = vec2(aUv.x, 1.0 - aUv.y);
        gl_Position = vec4(flippedUv * uUvFrame.xy + uUvFrame.zw, 0.0, 1.0);
    } else {
        gl_Position = uClipMatrix * vec4(aPos, 1.0);
    }
}
`;

const BASE_FRAG = `#version 300 es
precision highp float;
in vec3 vWorld;
flat in vec3 vNormal;
in vec2 vUv;
flat in int vSlot;
flat in float vFaceId;
flat in ivec2 vBlocks;
flat in float vScoped;

uniform sampler2D uBaseTex;
uniform sampler2D uDetailTex;
uniform int uActiveTexSlot;
uniform int uPassKind; // 0=untextured clay/blocks, 1=textured slot pass
uniform int uShowWhiteClay;
uniform int uBlockPickMode; // -1=none, 0=panel, 1=island
uniform vec3 uPalette[12];
uniform int uCutoutSlot;

layout(location=0) out vec4 oColor;
layout(location=1) out vec4 oWorld;
layout(location=2) out vec4 oNormal;
layout(location=3) out vec4 oUvBlock;

void main() {
    if (uPassKind == 0) {
        if (vSlot >= 0 && uShowWhiteClay == 0 && uBlockPickMode < 0) discard;
        vec3 baseCol = vSlot < 0 ? vec3(0.24, 0.26, 0.28) : vec3(0.91, 0.92, 0.90);
        if (uBlockPickMode >= 0 && vSlot >= 0) {
            int bid = uBlockPickMode == 0 ? vBlocks.x : vBlocks.y;
            if (bid >= 0) {
                baseCol = uPalette[bid % 12];
            }
        }
        oColor = vec4(baseCol, 1.0);
        oWorld = vec4(vWorld, vSlot >= 0 ? vFaceId : -vFaceId);
        oNormal = vec4(normalize(vNormal), float(vSlot));
        oUvBlock = vec4(vUv, float(vBlocks.x), float(vBlocks.y));
        return;
    }

    if (vSlot != uActiveTexSlot) discard;
    vec2 sampleUv = uCutoutSlot == vSlot ? fract(vUv) : clamp(vUv, vec2(0.0), vec2(1.0));
    vec4 texel = texture(uBaseTex, sampleUv);
    if (uCutoutSlot == vSlot && texel.a < 0.5) discard;
    float detail = texture(uDetailTex, sampleUv).r * (255.0 / 128.0);
    oColor = vec4(texel.rgb, 1.0);
    oWorld = vec4(vWorld, vFaceId);
    oNormal = vec4(normalize(vNormal), detail);
    oUvBlock = vec4(vUv, float(vBlocks.x), float(vBlocks.y));
}
`;

const SHADOW_VERT = `#version 300 es
precision highp float;
layout(location=0) in vec3 aPos;
layout(location=3) in vec3 aMeta;
layout(location=5) in float aLayerScope;
uniform mat4 uClipMatrix;
uniform int uUseScope;
flat out float vFaceId;
void main() {
    if (uUseScope != 0 && aLayerScope < 0.5) {
        gl_Position = vec4(3.0, 3.0, 3.0, 1.0);
        vFaceId = 0.0;
        return;
    }
    vFaceId = aMeta.z;
    gl_Position = uClipMatrix * vec4(aPos, 1.0);
}
`;

const SHADOW_FRAG = `#version 300 es
precision highp float;
flat in float vFaceId;
out vec4 oVis;
void main() {
    oVis = vec4(vFaceId, 0.0, 0.0, 1.0);
}
`;

const QUAD_VERT = `#version 300 es
precision highp float;
out vec2 vUv;
void main() {
    vec2 corner = vec2(float((gl_VertexID << 1) & 2), float(gl_VertexID & 2));
    vUv = corner;
    gl_Position = vec4(corner * 2.0 - 1.0, 0.0, 1.0);
}
`;

const LAYER_FRAG = `#version 300 es
precision highp float;
${GLSL_SHARED}

uniform sampler2D uDstColor;
uniform sampler2D uDstPbr;
uniform sampler2D uDstPick;
uniform sampler2D uWorldTex;
uniform sampler2D uNormalDetailTex;
uniform sampler2D uUvBlockTex;
uniform sampler2D uFaceMaskTex;
uniform sampler2D uArtTex;
uniform sampler2D uPrimaryVis;
uniform sampler2D uMirrorVis;

uniform int uLayerKind; // 0=projected, 1=recolor
uniform float uNodeIndex;
uniform int uUseFaceMask;

// Recolor uniforms
uniform int uRecolorMode;
uniform vec3 uTargetColor;
uniform vec3 uSampleColor;
uniform float uTolerance;
uniform float uStrength;
uniform int uPreserveShading;
uniform vec3 uHslShift;

// Projected uniforms
uniform mat4 uPrimaryMat;
uniform mat4 uMirrorMat;
uniform vec3 uPrimaryDir;
uniform vec3 uMirrorDir;
uniform vec2 uCenterPos;
uniform vec2 uDisplaySize;
uniform float uAngleRad;
uniform ivec2 uFlips;
uniform int uIsTile;
uniform int uIsMirrored;
uniform vec4 uCropBox;
uniform vec4 uFeatherBox;
uniform vec2 uFalloffCos;

// Common blend & PBR
uniform float uOpacity;
uniform int uBlendMode;
uniform float uDetailPreserve;
uniform vec4 uPbrSpec; // (smoothness, metalness, enabled, isPearl)

layout(location=0) out vec4 oColor;
layout(location=1) out vec4 oPbr;
layout(location=2) out vec4 oPick;

bool checkFaceAllowed(int faceIdx) {
    if (uUseFaceMask == 0) return true;
    int texW = textureSize(uFaceMaskTex, 0).x;
    ivec2 coord = ivec2(faceIdx % texW, faceIdx / texW);
    return texelFetch(uFaceMaskTex, coord, 0).r > 0.5;
}

bool isVisible(vec2 canvasPt, float faceId, sampler2D visMap) {
    ivec2 vSize = textureSize(visMap, 0);
    // Flip Y because WebGL FBO row 0 is bottom while canvasPt Y=0 is top!
    vec2 fboPt = vec2(canvasPt.x / 1600.0 * float(vSize.x), (1.0 - canvasPt.y / 960.0) * float(vSize.y));
    ivec2 lower = ivec2(floor(fboPt - 0.5));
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

vec4 sampleProjected(vec3 worldPos, vec3 worldNormal, float faceId, mat4 projMat, vec3 projDir, sampler2D visMap) {
    vec2 canvasPt = (projMat * vec4(worldPos, 1.0)).xy;
    if (canvasPt.x < -2.0 || canvasPt.y < -2.0 || canvasPt.x > 1602.0 || canvasPt.y > 962.0) return vec4(0.0);
    if (!isVisible(canvasPt, faceId, visMap)) return vec4(0.0);

    float cosInc = abs(dot(normalize(worldNormal), normalize(projDir)));
    float normWeight = uFalloffCos.y > uFalloffCos.x + 1e-5
        ? smoothstep(uFalloffCos.x, uFalloffCos.y, cosInc)
        : (cosInc >= uFalloffCos.x ? 1.0 : 0.0);
    if (normWeight <= 1e-4) return vec4(0.0);

    float c = cos(uAngleRad);
    float s = sin(uAngleRad);
    vec2 d = canvasPt - uCenterPos;
    vec2 local = vec2(d.x * c - d.y * s, d.x * s + d.y * c);
    vec4 sampled;
    float edgeWeight = 1.0;

    if (uIsTile != 0) {
        vec2 uv = local / max(uDisplaySize, vec2(1.0));
        if (uFlips.x != 0) uv.x = -uv.x;
        if (uFlips.y != 0) uv.y = -uv.y;
        sampled = texture(uArtTex, fract(uv));
    } else {
        vec2 uv = local / max(uDisplaySize, vec2(1.0)) + 0.5;
        if (uFlips.x != 0) uv.x = 1.0 - uv.x;
        if (uFlips.y != 0) uv.y = 1.0 - uv.y;
        float left = uCropBox.w, right = 1.0 - uCropBox.y;
        float top = uCropBox.x, bottom = 1.0 - uCropBox.z;
        if (uv.x < left || uv.x > right || uv.y < top || uv.y > bottom) return vec4(0.0);
        if (uFeatherBox.w > 1e-4) edgeWeight *= smoothstep(left, left + uFeatherBox.w, uv.x);
        if (uFeatherBox.y > 1e-4) edgeWeight *= smoothstep(right, right - uFeatherBox.y, uv.x);
        if (uFeatherBox.x > 1e-4) edgeWeight *= smoothstep(top, top + uFeatherBox.x, uv.y);
        if (uFeatherBox.z > 1e-4) edgeWeight *= smoothstep(bottom, bottom - uFeatherBox.z, uv.y);
        sampled = texture(uArtTex, uv);
    }
    sampled.a *= edgeWeight * normWeight;
    return sampled;
}

void main() {
    ivec2 at = ivec2(gl_FragCoord.xy);
    vec4 dst = texelFetch(uDstColor, at, 0);
    vec4 pbr = texelFetch(uDstPbr, at, 0);
    vec4 pick = texelFetch(uDstPick, at, 0);
    vec4 world = texelFetch(uWorldTex, at, 0);
    if (world.w <= 0.0) {
        oColor = dst; oPbr = pbr; oPick = pick; return;
    }
    int faceIdx = int(floor(world.w + 0.5)) - 1;
    if (!checkFaceAllowed(faceIdx)) {
        oColor = dst; oPbr = pbr; oPick = pick; return;
    }

    vec4 normDet = texelFetch(uNormalDetailTex, at, 0);
    vec3 normal = normDet.xyz;
    float detail = normDet.w > 0.01 ? normDet.w : 1.0;

    if (uLayerKind == 1) {
        vec3 srcRgb = uTargetColor;
        if (uRecolorMode == 0) {
            if (uPreserveShading != 0) srcRgb = clamp(uTargetColor * detail, 0.0, 1.0);
        } else if (uRecolorMode == 1) {
            vec3 diff = abs(dst.rgb - uSampleColor) * 255.0;
            float maxDiff = max(diff.r, max(diff.g, diff.b));
            if (maxDiff * 100.0 > uTolerance * 255.0) {
                oColor = dst; oPbr = pbr; oPick = pick; return;
            }
            if (uPreserveShading != 0) {
                float dstLum = dot(dst.rgb, vec3(0.299, 0.587, 0.114));
                float smpLum = max(dot(uSampleColor, vec3(0.299, 0.587, 0.114)), 0.08);
                srcRgb = clamp(uTargetColor * clamp(dstLum / smpLum, 0.35, 1.65), 0.0, 1.0);
            }
        } else {
            vec3 hsl = rgb2hsl(dst.rgb);
            hsl.x = fract(hsl.x + uHslShift.x / 360.0);
            hsl.y = clamp(hsl.y * (1.0 + uHslShift.y) + max(0.0, uHslShift.y) * 0.2 * (1.0 - hsl.y), 0.0, 1.0);
            hsl.z = clamp(hsl.z + uHslShift.z * 0.5, 0.0, 1.0);
            srcRgb = hsl2rgb(hsl);
        }
        float effAlpha = clamp(uStrength * uOpacity, 0.0, 1.0);
        float extraDet = (uRecolorMode == 0 && uPreserveShading != 0) ? 0.0 : uDetailPreserve;
        oColor = compositeOver(dst, srcRgb, effAlpha, uBlendMode, detail, extraDet);
        if (uPbrSpec.z > 0.5) {
            oPbr = vec4(mix(pbr.rg, uPbrSpec.xy, effAlpha), max(pbr.b, effAlpha), uPbrSpec.w);
        } else {
            oPbr = pbr;
        }
        oPick = uNodeIndex > 0.0 ? vec4(uNodeIndex, 0.0, 0.0, 1.0) : pick;
        return;
    }

    vec4 hit = sampleProjected(world.xyz, normal, world.w, uPrimaryMat, uPrimaryDir, uPrimaryVis);
    float pickedSign = 1.0;
    if (uIsMirrored != 0) {
        vec4 mir = sampleProjected(world.xyz, normal, world.w, uMirrorMat, uMirrorDir, uMirrorVis);
        if (mir.a > hit.a) { hit = mir; pickedSign = -1.0; }
    }
    float effAlpha = clamp(hit.a * uOpacity, 0.0, 1.0);
    if (effAlpha <= 1e-4) {
        oColor = dst; oPbr = pbr; oPick = pick; return;
    }
    oColor = compositeOver(dst, hit.rgb, effAlpha, uBlendMode, detail, uDetailPreserve);
    if (uPbrSpec.z > 0.5) {
        oPbr = vec4(mix(pbr.rg, uPbrSpec.xy, effAlpha), max(pbr.b, effAlpha), uPbrSpec.w);
    } else {
        oPbr = pbr;
    }
    oPick = uNodeIndex > 0.0 ? vec4(pickedSign * uNodeIndex, 0.0, 0.0, 1.0) : pick;
}
`;

const PRESENT_FRAG = `#version 300 es
precision highp float;
in vec2 vUv;
uniform sampler2D uColorTex;
uniform sampler2D uPbrTex;
uniform sampler2D uPickTex;
uniform sampler2D uWorldTex;
uniform sampler2D uNormalDetailTex;
uniform sampler2D uUvBlockTex;
uniform sampler2D uDraftMaskTex;

uniform int uIsUvView;
uniform vec3 uLightDir;
uniform vec3 uViewDir;
uniform float uSelectedLayerIdx;
uniform ivec2 uHoveredBlock; // (panelId, islandId)
uniform int uBlockPickMode; // -1=none, 0=panel, 1=island
uniform int uHighlightStyle; // 0=none, 1=combo/manual, 2=smart purple-blue, 3=proposal
uniform int uHoverStyle; // 0=teal, 1=smart purple-blue
uniform float uTime;

out vec4 oFinal;

bool isFaceSelected(ivec2 px, ivec2 size, int mW) {
    ivec2 c = clamp(px, ivec2(0), size - 1);
    float w = texelFetch(uWorldTex, c, 0).w;
    if (w <= 0.0) return false;
    int f = int(floor(w + 0.5)) - 1;
    return texelFetch(uDraftMaskTex, ivec2(f % mW, f / mW), 0).r > 0.5;
}

void main() {
    ivec2 size = textureSize(uColorTex, 0);
    ivec2 at = clamp(ivec2(vUv * vec2(size)), ivec2(0), size - 1);
    vec4 world = texelFetch(uWorldTex, at, 0);
    if (world.w == 0.0) {
        // Stage background gradient
        float vig = length(vUv - 0.5);
        vec3 bg = mix(vec3(0.118, 0.149, 0.172), vec3(0.082, 0.098, 0.114), vig * 1.15);
        oFinal = vec4(bg, 1.0);
        return;
    }

    vec3 albedo = texelFetch(uColorTex, at, 0).rgb;
    vec4 pbr = texelFetch(uPbrTex, at, 0);
    vec3 normal = normalize(texelFetch(uNormalDetailTex, at, 0).xyz);
    vec4 uvBlk = texelFetch(uUvBlockTex, at, 0);
    ivec2 blk = ivec2(floor(uvBlk.zw + 0.5));

    vec3 lit = albedo;
    if (uIsUvView == 0) {
        float ndl = abs(dot(normal, normalize(uLightDir)));
        float shade = 0.50 + 0.50 * ndl;
        float smoothness = pbr.b > 0.01 ? pbr.r : 0.36;
        float metalness = pbr.b > 0.01 ? pbr.g : 0.0;
        vec3 halfVec = normalize(normalize(uLightDir) + normalize(uViewDir));
        float ndh = max(abs(dot(normal, halfVec)), 0.0);
        float shininess = mix(8.0, 140.0, smoothness * smoothness);
        float spec = pow(ndh, shininess) * mix(0.05, 0.65, smoothness);
        vec3 specCol = mix(vec3(1.0), albedo * 1.25 + 0.15, metalness);
        if (pbr.a > 0.5) {
            // Subtle pearlescent view iridescence
            float fres = 1.0 - abs(dot(normal, normalize(uViewDir)));
            specCol = mix(specCol, vec3(0.64, 0.92, 0.85), clamp(fres * 0.65, 0.0, 0.65));
        }
        lit = albedo * mix(shade, 0.35 + 0.75 * shade, metalness) + specCol * spec;
    } else {
        // Subtle UV seam edge indicator when adjacent pixel belongs to another UV island
        ivec2 rAt = min(at + ivec2(1, 0), size - 1);
        ivec2 uAt = min(at + ivec2(0, 1), size - 1);
        float rIsl = texelFetch(uUvBlockTex, rAt, 0).w;
        float uIsl = texelFetch(uUvBlockTex, uAt, 0).w;
        if (abs(rIsl - uvBlk.w) > 0.5 || abs(uIsl - uvBlk.w) > 0.5) {
            lit = mix(lit, vec3(0.64, 0.88, 0.81), 0.45);
        }
    }

    // Selected / Multi-select / Smart-select / Proposal highlight with crisp outline
    if (uHighlightStyle > 0) {
        int mW = textureSize(uDraftMaskTex, 0).x;
        bool inMask = world.w > 0.0 && isFaceSelected(at, size, mW);
        if (inMask) {
            bool innerEdge = false;
            for (int r = 1; r <= 2; ++r) {
                if (!isFaceSelected(at + ivec2(r, 0), size, mW) ||
                    !isFaceSelected(at + ivec2(-r, 0), size, mW) ||
                    !isFaceSelected(at + ivec2(0, r), size, mW) ||
                    !isFaceSelected(at + ivec2(0, -r), size, mW)) {
                    innerEdge = true;
                }
            }
            if (uHighlightStyle == 2) {
                // Purple-blue smart selection effect
                float grad = clamp(vUv.x * 0.58 + vUv.y * 0.42, 0.0, 1.0);
                float wave = 0.5 + 0.5 * sin((gl_FragCoord.x * 0.04 - gl_FragCoord.y * 0.03) - uTime * 2.6);
                vec3 smartFill = mix(vec3(0.32, 0.54, 1.0), vec3(0.68, 0.34, 1.0), clamp(grad * 0.8 + wave * 0.2, 0.0, 1.0));
                float hatch = step(0.74, fract((gl_FragCoord.x - gl_FragCoord.y) / 9.0));
                float fillAmt = uBlockPickMode >= 0 ? (0.62 + 0.12 * wave + 0.08 * hatch) : (0.42 + 0.10 * wave + 0.06 * hatch);
                lit = mix(lit * 1.08, smartFill, fillAmt);
                if (innerEdge) {
                    lit = mix(vec3(0.56, 0.86, 1.0), vec3(0.90, 0.68, 1.0), 0.5 + 0.5 * wave);
                }
            } else if (uHighlightStyle == 1) {
                // High-contrast manual / multi-block selection (unmistakable amber-gold + hatch + bright rim)
                float hatch = step(0.62, fract((gl_FragCoord.x + gl_FragCoord.y) / 10.0));
                vec3 selTint = mix(vec3(1.0, 0.78, 0.22), vec3(1.0, 0.90, 0.48), hatch);
                float fillAmt = uBlockPickMode >= 0 ? (0.58 + 0.14 * hatch) : (0.40 + 0.10 * hatch);
                lit = mix(lit * 1.12, selTint, fillAmt);
                if (innerEdge) {
                    lit = vec3(1.0, 0.96, 0.72);
                }
            } else {
                // Agent proposal preview highlight
                lit = mix(lit, vec3(0.42, 0.92, 0.82), 0.34);
                if (innerEdge) {
                    lit = vec3(0.78, 1.0, 0.94);
                }
            }
        } else {
            // Dim unselected rainbow blocks during picking so selected blocks pop out immediately
            if (uBlockPickMode >= 0) {
                float lum = dot(lit, vec3(0.299, 0.587, 0.114));
                vec3 dimmed = uHighlightStyle == 2
                    ? vec3(lum * 0.48, lum * 0.52, lum * 0.66)
                    : vec3(lum * 0.52);
                lit = mix(lit, dimmed, 0.68);
            }
            // Subtle 1px outer halo around selected regions
            bool outerEdge =
                isFaceSelected(at + ivec2(1, 0), size, mW) ||
                isFaceSelected(at + ivec2(-1, 0), size, mW) ||
                isFaceSelected(at + ivec2(0, 1), size, mW) ||
                isFaceSelected(at + ivec2(0, -1), size, mW);
            if (outerEdge) {
                vec3 halo = uHighlightStyle == 2
                    ? vec3(0.56, 0.66, 1.0)
                    : uHighlightStyle == 1
                    ? vec3(1.0, 0.84, 0.34)
                    : vec3(0.58, 0.94, 0.86);
                lit = mix(lit, halo, 0.75);
            }
        }
    }

    // Bidirectional 3D <-> UV hover cross-highlight (respects Panel vs UV Island mode!)
    int hoverTargetId = uBlockPickMode == 1 ? uHoveredBlock.y : uHoveredBlock.x;
    int pixelBlockId = uBlockPickMode == 1 ? blk.y : blk.x;
    if (hoverTargetId >= 0 && pixelBlockId == hoverTargetId) {
        bool hoverEdge = false;
        for (int dy = -1; dy <= 1; ++dy) {
            for (int dx = -1; dx <= 1; ++dx) {
                if (dx == 0 && dy == 0) continue;
                ivec2 nb = clamp(at + ivec2(dx, dy), ivec2(0), size - 1);
                ivec2 nbBlk = ivec2(floor(texelFetch(uUvBlockTex, nb, 0).zw + 0.5));
                int nbId = uBlockPickMode == 1 ? nbBlk.y : nbBlk.x;
                if (nbId != hoverTargetId) hoverEdge = true;
            }
        }
        vec3 hovFill = uHoverStyle == 1 ? vec3(0.46, 0.62, 1.0) : vec3(0.58, 0.94, 0.86);
        vec3 hovEdge = uHoverStyle == 1 ? vec3(0.76, 0.82, 1.0) : vec3(0.86, 1.0, 0.96);
        lit = mix(lit, hovFill, 0.30);
        if (hoverEdge) {
            lit = mix(lit, hovEdge, 0.88);
        }
    }

    // Active layer selection outline
    if (uSelectedLayerIdx > 0.5) {
        float cPick = abs(texelFetch(uPickTex, at, 0).r);
        if (abs(cPick - uSelectedLayerIdx) >= 0.25) {
            bool neighborHit = false;
            for (int dy = -1; dy <= 1; ++dy) {
                for (int dx = -1; dx <= 1; ++dx) {
                    ivec2 nb = clamp(at + ivec2(dx, dy), ivec2(0), size - 1);
                    if (abs(abs(texelFetch(uPickTex, nb, 0).r) - uSelectedLayerIdx) < 0.25) {
                        neighborHit = true;
                    }
                }
            }
            if (neighborHit) lit = vec3(0.64, 0.88, 0.81);
        }
    }

    oFinal = vec4(clamp(lit, 0.0, 1.0), 1.0);
}
`;

interface ScopeMaskEntry {
  key: string;
  faceMask: Uint8Array;
  tex: WebGLTexture;
}

export class WebGL2Engine {
  private gl: WebGL2RenderingContext;
  private baseProg: WebGLProgram;
  private shadowProg: WebGLProgram;
  private layerProg: WebGLProgram;
  private presentProg: WebGLProgram;

  private meshVao: WebGLVertexArrayObject | null = null;
  private quadVao: WebGLVertexArrayObject;
  private geomBuf: WebGLBuffer | null = null;
  private blockBuf: WebGLBuffer | null = null;
  private scopeAttrBuf: WebGLBuffer | null = null;
  private vertexCount = 0;
  private faceCount = 0;

  private bboxCenter: [number, number, number] = [0, 1, 0];
  private bboxRadius = 10;
  private midline = 0;
  private cutoutSlot = -1;

  private templateTex = new Map<number, WebGLTexture>();
  private detailTex = new Map<number, WebGLTexture>();
  private proofTex = new Map<string, { tex: WebGLTexture }>();
  private proofVersion = 0;
  private artTex = new Map<string, { tex: WebGLTexture; width: number; height: number }>();
  private scopeMaskCache = new Map<string, ScopeMaskEntry>();
  private pending = new Set<string>();
  private failed = new Set<string>();
  private modelVersion = 0;
  frameStatus: 'loading' | 'failed' | 'ready' = 'loading';
  private whiteMaskTex: WebGLTexture;
  private draftMaskTex: WebGLTexture;
  private lastDraftKey = '';

  // FBOs
  private fboW = 0;
  private fboH = 0;
  private gbufferFbo: WebGLFramebuffer | null = null;
  private colorPing: [WebGLTexture | null, WebGLTexture | null] = [null, null];
  private pbrPing: [WebGLTexture | null, WebGLTexture | null] = [null, null];
  private pickPing: [WebGLTexture | null, WebGLTexture | null] = [null, null];
  private worldTex: WebGLTexture | null = null;
  private normalDetailTex: WebGLTexture | null = null;
  private uvBlockTex: WebGLTexture | null = null;
  private depthRb: WebGLRenderbuffer | null = null;
  private compFbos: [WebGLFramebuffer | null, WebGLFramebuffer | null] = [null, null];

  // Visibility cache
  private visFbo: WebGLFramebuffer;
  private visDepth: WebGLRenderbuffer;
  private visCache = new Map<string, WebGLTexture>();

  public onResourceLoaded: (() => void) | null = null;

  constructor(canvas: HTMLCanvasElement) {
    const gl = canvas.getContext('webgl2', {
      alpha: false,
      antialias: false,
      preserveDrawingBuffer: true,
    });
    if (!gl) throw new Error('当前环境不支持 WebGL2');
    const ext = gl.getExtension('EXT_color_buffer_float');
    if (!ext) throw new Error('WebGL2 缺少 EXT_color_buffer_float 浮点帧缓冲支持');

    this.gl = gl;
    this.baseProg = this.compileProgram(BASE_VERT, BASE_FRAG);
    this.shadowProg = this.compileProgram(SHADOW_VERT, SHADOW_FRAG);
    this.layerProg = this.compileProgram(QUAD_VERT, LAYER_FRAG);
    this.presentProg = this.compileProgram(QUAD_VERT, PRESENT_FRAG);

    const qVao = gl.createVertexArray()!;
    this.quadVao = qVao;

    this.whiteMaskTex = this.createMaskTexture(new Uint8Array([255]), 1, 1);
    this.draftMaskTex = this.createMaskTexture(new Uint8Array([0]), 1, 1);

    this.visFbo = gl.createFramebuffer()!;
    this.visDepth = gl.createRenderbuffer()!;
    gl.bindRenderbuffer(gl.RENDERBUFFER, this.visDepth);
    gl.renderbufferStorage(gl.RENDERBUFFER, gl.DEPTH_COMPONENT24, CANVAS_W, CANVAS_H);
  }

  private compileProgram(vsSrc: string, fsSrc: string): WebGLProgram {
    const gl = this.gl;
    const vs = gl.createShader(gl.VERTEX_SHADER)!;
    gl.shaderSource(vs, vsSrc);
    gl.compileShader(vs);
    if (!gl.getShaderParameter(vs, gl.COMPILE_STATUS)) {
      throw new Error(`VS compile error: ${gl.getShaderInfoLog(vs)}`);
    }
    const fs = gl.createShader(gl.FRAGMENT_SHADER)!;
    gl.shaderSource(fs, fsSrc);
    gl.compileShader(fs);
    if (!gl.getShaderParameter(fs, gl.COMPILE_STATUS)) {
      throw new Error(`FS compile error: ${gl.getShaderInfoLog(fs)}`);
    }
    const prog = gl.createProgram()!;
    gl.attachShader(prog, vs);
    gl.attachShader(prog, fs);
    gl.linkProgram(prog);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) {
      throw new Error(`Program link error: ${gl.getProgramInfoLog(prog)}`);
    }
    gl.deleteShader(vs);
    gl.deleteShader(fs);
    return prog;
  }

  private createMaskTexture(bytes: Uint8Array, w: number, h: number): WebGLTexture {
    const gl = this.gl;
    const tex = gl.createTexture()!;
    gl.bindTexture(gl.TEXTURE_2D, tex);
    gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.R8, w, h, 0, gl.RED, gl.UNSIGNED_BYTE, bytes);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    return tex;
  }

  async loadVehicleModel(meta: VehicleMeta): Promise<void> {
    const gl = this.gl;
    const version = ++this.modelVersion;
    const [geomFloats, blockInts] = await Promise.all([api.fetchGeometryBuffer(), api.fetchBlocksBuffer()]);
    if (version !== this.modelVersion) return;

    this.faceCount = meta.face_count;
    this.vertexCount = this.faceCount * 3;
    this.midline = meta.midline;
    const cutoutPart = meta.parts.find((p) => p.is_tiled_cutout);
    this.cutoutSlot = cutoutPart ? cutoutPart.slot : -1;

    const bmin = meta.bbox.min;
    const bmax = meta.bbox.max;
    this.bboxCenter = [(bmin[0] + bmax[0]) * 0.5, (bmin[1] + bmax[1]) * 0.5, (bmin[2] + bmax[2]) * 0.5];
    this.bboxRadius = Math.max(
      Math.hypot(bmax[0] - bmin[0], bmax[1] - bmin[1], bmax[2] - bmin[2]),
      1e-3
    );

    // Expand per-face blockInts (faceCount * 2) to per-vertex Float32Array (vertexCount * 2)
    const vertBlocks = new Float32Array(this.vertexCount * 2);
    for (let f = 0; f < this.faceCount; f++) {
      const pid = blockInts[f * 2];
      const iid = blockInts[f * 2 + 1];
      for (let k = 0; k < 3; k++) {
        const base = (f * 3 + k) * 2;
        vertBlocks[base] = pid;
        vertBlocks[base + 1] = iid;
      }
    }

    const defaultScopeVert = new Float32Array(this.vertexCount).fill(1);

    if (this.meshVao) gl.deleteVertexArray(this.meshVao);
    if (this.geomBuf) gl.deleteBuffer(this.geomBuf);
    if (this.blockBuf) gl.deleteBuffer(this.blockBuf);
    if (this.scopeAttrBuf) gl.deleteBuffer(this.scopeAttrBuf);

    const vao = gl.createVertexArray()!;
    gl.bindVertexArray(vao);

    const gBuf = gl.createBuffer()!;
    gl.bindBuffer(gl.ARRAY_BUFFER, gBuf);
    gl.bufferData(gl.ARRAY_BUFFER, geomFloats, gl.STATIC_DRAW);
    const stride = 11 * 4;
    gl.enableVertexAttribArray(0);
    gl.vertexAttribPointer(0, 3, gl.FLOAT, false, stride, 0);
    gl.enableVertexAttribArray(1);
    gl.vertexAttribPointer(1, 3, gl.FLOAT, false, stride, 12);
    gl.enableVertexAttribArray(2);
    gl.vertexAttribPointer(2, 2, gl.FLOAT, false, stride, 24);
    gl.enableVertexAttribArray(3);
    gl.vertexAttribPointer(3, 3, gl.FLOAT, false, stride, 32);

    const bBuf = gl.createBuffer()!;
    gl.bindBuffer(gl.ARRAY_BUFFER, bBuf);
    gl.bufferData(gl.ARRAY_BUFFER, vertBlocks, gl.STATIC_DRAW);
    gl.enableVertexAttribArray(4);
    gl.vertexAttribPointer(4, 2, gl.FLOAT, false, 0, 0);

    const sBuf = gl.createBuffer()!;
    gl.bindBuffer(gl.ARRAY_BUFFER, sBuf);
    gl.bufferData(gl.ARRAY_BUFFER, defaultScopeVert, gl.DYNAMIC_DRAW);
    gl.enableVertexAttribArray(5);
    gl.vertexAttribPointer(5, 1, gl.FLOAT, false, 0, 0);

    gl.bindVertexArray(null);
    this.meshVao = vao;
    this.geomBuf = gBuf;
    this.blockBuf = bBuf;
    this.scopeAttrBuf = sBuf;

    // Clear old vehicle textures & caches
    this.templateTex.forEach((t) => gl.deleteTexture(t));
    this.detailTex.forEach((t) => gl.deleteTexture(t));
    this.artTex.forEach((e) => gl.deleteTexture(e.tex));
    this.proofTex.forEach((e) => gl.deleteTexture(e.tex));
    this.visCache.forEach((t) => gl.deleteTexture(t));
    this.scopeMaskCache.forEach((e) => gl.deleteTexture(e.tex));
    this.templateTex.clear();
    this.detailTex.clear();
    this.artTex.clear();
    this.pending.clear();
    this.failed.clear();
    this.proofTex.clear();
    this.visCache.clear();
    this.scopeMaskCache.clear();

    // Load template & detail textures in parallel
    await Promise.all(
      meta.parts.flatMap((part) => {
        const wrap = part.is_tiled_cutout ? gl.REPEAT : gl.CLAMP_TO_EDGE;
        return ['template', 'detail'].map(async (kind) => {
          const url = engineUrl(`/api/texture/${kind}/${part.slot}?v=${version}`);
          const { tex } = await this.loadImageTexture(url, wrap, kind === 'template');
          if (version !== this.modelVersion) gl.deleteTexture(tex);
          else (kind === 'template' ? this.templateTex : this.detailTex).set(part.slot, tex);
        });
      })
    );
  }

  // Only resources needed by the current frame count. An undone layer may still be loading.
  beginFrame(proofVersion: number) {
    this.frameStatus = 'ready';
    if (proofVersion !== this.proofVersion) {
      this.proofVersion = proofVersion;
      this.proofTex.forEach(({ tex }) => this.gl.deleteTexture(tex));
      this.proofTex.clear();
    }
  }

  retryFailed() {
    this.failed.clear();
  }

  private resource<T extends { tex: WebGLTexture }>(
    cache: Map<string, T>, key: string, load: () => Promise<T>
  ): T | null {
    const hit = cache.get(key);
    if (hit) return hit;
    if (this.failed.has(key)) {
      this.frameStatus = 'failed';
      return null;
    }
    if (this.frameStatus !== 'failed') this.frameStatus = 'loading';
    if (!this.pending.has(key)) {
      this.pending.add(key);
      const model = this.modelVersion;
      const proof = this.proofVersion;
      load().then((entry) => {
        if (model !== this.modelVersion || (key.startsWith('proof:') && proof !== this.proofVersion)) {
          this.gl.deleteTexture(entry.tex);
        } else {
          cache.set(key, entry);
        }
      }).catch(() => {
        if (model === this.modelVersion) this.failed.add(key);
      }).finally(() => {
        if (model !== this.modelVersion) return;
        this.pending.delete(key);
        this.onResourceLoaded?.();
      });
    }
    return null;
  }

  private async loadImageTexture(url: string, wrap: number, mipmap: boolean) {
    const gl = this.gl;
    const img = new Image();
    img.crossOrigin = 'anonymous';
    img.src = url;
    await img.decode();
    const tex = gl.createTexture()!;
    gl.bindTexture(gl.TEXTURE_2D, tex);
    gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, 0);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, img);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, wrap);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, wrap);
    if (mipmap) {
      gl.generateMipmap(gl.TEXTURE_2D);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
    } else {
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
    }
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    return { tex, width: img.naturalWidth, height: img.naturalHeight };
  }

  private ensureFboSize(w: number, h: number): void {
    if (this.fboW === w && this.fboH === h && this.gbufferFbo) return;
    const gl = this.gl;
    this.fboW = w;
    this.fboH = h;

    const delTex = (t: WebGLTexture | null) => t && gl.deleteTexture(t);
    this.colorPing.forEach(delTex);
    this.pbrPing.forEach(delTex);
    this.pickPing.forEach(delTex);
    delTex(this.worldTex);
    delTex(this.normalDetailTex);
    delTex(this.uvBlockTex);
    if (this.depthRb) gl.deleteRenderbuffer(this.depthRb);
    if (this.gbufferFbo) gl.deleteFramebuffer(this.gbufferFbo);
    this.compFbos.forEach((f) => f && gl.deleteFramebuffer(f));

    const makeTex = (internalFormat: number, format: number, type: number) => {
      const t = gl.createTexture()!;
      gl.bindTexture(gl.TEXTURE_2D, t);
      gl.texImage2D(gl.TEXTURE_2D, 0, internalFormat, w, h, 0, format, type, null);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
      return t;
    };

    this.colorPing = [
      makeTex(gl.RGBA8, gl.RGBA, gl.UNSIGNED_BYTE),
      makeTex(gl.RGBA8, gl.RGBA, gl.UNSIGNED_BYTE),
    ];
    this.pbrPing = [
      makeTex(gl.RGBA8, gl.RGBA, gl.UNSIGNED_BYTE),
      makeTex(gl.RGBA8, gl.RGBA, gl.UNSIGNED_BYTE),
    ];
    this.pickPing = [
      makeTex(gl.R32F, gl.RED, gl.FLOAT),
      makeTex(gl.R32F, gl.RED, gl.FLOAT),
    ];
    this.worldTex = makeTex(gl.RGBA32F, gl.RGBA, gl.FLOAT);
    this.normalDetailTex = makeTex(gl.RGBA32F, gl.RGBA, gl.FLOAT);
    this.uvBlockTex = makeTex(gl.RGBA32F, gl.RGBA, gl.FLOAT);

    this.depthRb = gl.createRenderbuffer()!;
    gl.bindRenderbuffer(gl.RENDERBUFFER, this.depthRb);
    gl.renderbufferStorage(gl.RENDERBUFFER, gl.DEPTH_COMPONENT24, w, h);

    this.gbufferFbo = gl.createFramebuffer()!;
    gl.bindFramebuffer(gl.FRAMEBUFFER, this.gbufferFbo);
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, this.colorPing[0], 0);
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT1, gl.TEXTURE_2D, this.worldTex, 0);
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT2, gl.TEXTURE_2D, this.normalDetailTex, 0);
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT3, gl.TEXTURE_2D, this.uvBlockTex, 0);
    gl.framebufferRenderbuffer(gl.FRAMEBUFFER, gl.DEPTH_ATTACHMENT, gl.RENDERBUFFER, this.depthRb);
    gl.drawBuffers([
      gl.COLOR_ATTACHMENT0,
      gl.COLOR_ATTACHMENT1,
      gl.COLOR_ATTACHMENT2,
      gl.COLOR_ATTACHMENT3,
    ]);

    for (let i = 0; i < 2; i++) {
      const cf = gl.createFramebuffer()!;
      gl.bindFramebuffer(gl.FRAMEBUFFER, cf);
      gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, this.colorPing[i], 0);
      gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT1, gl.TEXTURE_2D, this.pbrPing[i], 0);
      gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT2, gl.TEXTURE_2D, this.pickPing[i], 0);
      gl.drawBuffers([gl.COLOR_ATTACHMENT0, gl.COLOR_ATTACHMENT1, gl.COLOR_ATTACHMENT2]);
      this.compFbos[i] = cf;
    }
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
  }

  private getScopeMaskEntry(
    scopeChain: (string | string[])[],
    groups: Record<string, string[]>
  ): ScopeMaskEntry | null {
    if (!scopeChain.length) return null;
    // The local group can be newer than the engine's debounced /project/sync.
    const resolved = scopeChain.map(s =>
      typeof s === 'string' && s.startsWith('组合/') ? groups[s.slice(3)] ?? s : s
    );
    const key = JSON.stringify(resolved);
    return this.resource(this.scopeMaskCache, key, async () => {
      const res = await api.fetchScopeMask(resolved, false);
      const gzBytes = Uint8Array.from(atob(res.face_mask_b64), c => c.charCodeAt(0));
      const rawBuf = await new Response(
        new Blob([gzBytes]).stream().pipeThrough(new DecompressionStream('gzip'))
      ).arrayBuffer();
      const faceMask = new Uint8Array(rawBuf);
      if (faceMask.length !== this.faceCount) throw new Error('Invalid face mask size');
      const texW = 2048;
      const texH = Math.ceil(faceMask.length / texW);
      const padded = new Uint8Array(texW * texH);
      for (let i = 0; i < faceMask.length; i++) padded[i] = faceMask[i] ? 255 : 0;
      return { key, faceMask, tex: this.createMaskTexture(padded, texW, texH) };
    });
  }

  private getLayerArt(node: LayerNode, project: ProjectV3) {
    const kind = node.kind;
    if ((kind === 'decal' || kind === 'tile') && node.asset_id) {
      const aid = node.asset_id;
      const sha = project.assets[aid]?.sha256 || aid;
      const wrap = kind === 'tile' ? this.gl.REPEAT : this.gl.CLAMP_TO_EDGE;
      return this.resource(this.artTex, `asset:${aid}:${sha}:${wrap}`, () =>
        this.loadImageTexture(engineUrl(`/api/texture/asset/${aid}?sha=${sha}`), wrap, true)
      );
    }
    if (kind === 'text' || kind === 'shape') {
      const spec = kind === 'text' ? node.text_spec : node.shape_spec;
      return this.resource(this.artTex, `param:${kind}:${JSON.stringify(spec)}`, async () => {
        const res = await api.renderParametric(kind, spec);
        return this.loadImageTexture(engineUrl(res.url), this.gl.CLAMP_TO_EDGE, true);
      });
    }
    this.frameStatus = 'failed';
    return null;
  }

  private getVisibilityMap(
    cam: [number, number, number, number, number, number],
    scopeEntry: ScopeMaskEntry | null,
    reflected: boolean
  ): WebGLTexture {
    const key = JSON.stringify([cam.map((v) => Math.round(v * 100) / 100), scopeEntry?.key, reflected]);
    const cached = this.visCache.get(key);
    if (cached) return cached;

    const gl = this.gl;

    // Update per-vertex scope attribute if scoped
    gl.bindBuffer(gl.ARRAY_BUFFER, this.scopeAttrBuf);
    if (scopeEntry) {
      const vertFlags = new Float32Array(this.vertexCount);
      for (let f = 0; f < this.faceCount; f++) {
        const val = scopeEntry.faceMask[f] ? 1 : 0;
        vertFlags[f * 3] = val;
        vertFlags[f * 3 + 1] = val;
        vertFlags[f * 3 + 2] = val;
      }
      gl.bufferSubData(gl.ARRAY_BUFFER, 0, vertFlags);
    }

    const visTex = gl.createTexture()!;
    gl.bindTexture(gl.TEXTURE_2D, visTex);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.R32F, CANVAS_W, CANVAS_H, 0, gl.RED, gl.FLOAT, null);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);

    gl.bindFramebuffer(gl.FRAMEBUFFER, this.visFbo);
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, visTex, 0);
    gl.framebufferRenderbuffer(gl.FRAMEBUFFER, gl.DEPTH_ATTACHMENT, gl.RENDERBUFFER, this.visDepth);
    gl.drawBuffers([gl.COLOR_ATTACHMENT0]);
    gl.viewport(0, 0, CANVAS_W, CANVAS_H);
    gl.enable(gl.DEPTH_TEST);
    gl.depthFunc(gl.LEQUAL);
    gl.clearBufferfv(gl.COLOR, 0, [0, 0, 0, 0]);
    gl.clearBufferfi(gl.DEPTH_STENCIL, 0, 1.0, 0);

    const modelMat = buildModelMatrix(cam, reflected, this.midline);
    const clipMat = buildClipMatrix(modelMat, CANVAS_W, CANVAS_H, this.bboxCenter, this.bboxRadius);
    gl.useProgram(this.shadowProg);
    gl.uniformMatrix4fv(gl.getUniformLocation(this.shadowProg, 'uClipMatrix'), false, clipMat);
    gl.uniform1i(gl.getUniformLocation(this.shadowProg, 'uUseScope'), scopeEntry ? 1 : 0);
    gl.bindVertexArray(this.meshVao);
    gl.drawArrays(gl.TRIANGLES, 0, this.vertexCount);
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);

    if (this.visCache.size >= 20) {
      const oldestKey = this.visCache.keys().next().value;
      if (oldestKey) {
        const oldT = this.visCache.get(oldestKey);
        if (oldT) gl.deleteTexture(oldT);
        this.visCache.delete(oldestKey);
      }
    }
    this.visCache.set(key, visTex);
    return visTex;
  }

  renderScene(opts: {
    viewportRect: [number, number, number, number]; // [x, y, w, h] in GL framebuffer pixels
    meta: VehicleMeta;
    project: ProjectV3;
    overrideNodes?: LayerNode[];
    camera: [number, number, number, number, number, number];
    activeScope: string | string[];
    comboDraft: string[] | null;
    proposalMembers?: string[];
    highlightScope?: string | string[] | null;
    highlightStyle?: 0 | 1 | 2 | 3;
    hoverStyle?: 0 | 1;
    timeSec?: number;
    showWhiteClay: boolean;
    showProof: boolean;
    blockPickMode: -1 | 0 | 1;
    pendingNode: LayerNode | null;
    ghostCursor: [number, number] | null;
    selectedNodeId: string | null;
    hoveredBlock: [number, number];
    lightAngles: [number, number];
    uvMode?: { slot: number };
  }): void {
    if (!this.meshVao || !this.vertexCount) return;
    const gl = this.gl;
    const [vx, vy, vw, vh] = opts.viewportRect;
    if (vw < 4 || vh < 4) return;
    this.ensureFboSize(vw, vh);

    // 1. Update activeScope isolation buffer if needed
    const hasActiveScope = Array.isArray(opts.activeScope)
      ? opts.activeScope.length > 0
      : Boolean(opts.activeScope);
    let isolateFlag = 0;
    if (hasActiveScope && opts.blockPickMode < 0 && !opts.proposalMembers?.length) {
      const entry = this.getScopeMaskEntry([opts.activeScope], opts.project.groups);
      if (entry) {
        isolateFlag = 1;
        const vertFlags = new Float32Array(this.vertexCount);
        for (let f = 0; f < this.faceCount; f++) {
          const val = entry.faceMask[f] ? 1 : 0;
          vertFlags[f * 3] = val;
          vertFlags[f * 3 + 1] = val;
          vertFlags[f * 3 + 2] = val;
        }
        gl.bindBuffer(gl.ARRAY_BUFFER, this.scopeAttrBuf);
        gl.bufferSubData(gl.ARRAY_BUFFER, 0, vertFlags);
      }
    }

    // 2. Render Base G-Buffer into colorPing[0], worldTex, normalDetailTex, uvBlockTex
    gl.bindFramebuffer(gl.FRAMEBUFFER, this.gbufferFbo);
    gl.viewport(0, 0, vw, vh);
    gl.disable(gl.SCISSOR_TEST);
    gl.enable(gl.DEPTH_TEST);
    gl.depthFunc(gl.LEQUAL);
    gl.disable(gl.BLEND);
    gl.clearBufferfv(gl.COLOR, 0, [0, 0, 0, 0]);
    gl.clearBufferfv(gl.COLOR, 1, [0, 0, 0, 0]);
    gl.clearBufferfv(gl.COLOR, 2, [0, 0, 0, 0]);
    gl.clearBufferfv(gl.COLOR, 3, [-1, -1, -1, -1]);
    gl.clearBufferfi(gl.DEPTH_STENCIL, 0, 1.0, 0);

    const modelMat = buildModelMatrix(opts.camera, false, this.midline);
    const clipMat = buildClipMatrix(modelMat, vw, vh, this.bboxCenter, this.bboxRadius);

    gl.useProgram(this.baseProg);
    gl.uniformMatrix4fv(gl.getUniformLocation(this.baseProg, 'uClipMatrix'), false, clipMat);
    gl.uniform1i(gl.getUniformLocation(this.baseProg, 'uIsolateScope'), isolateFlag);
    gl.uniform1i(gl.getUniformLocation(this.baseProg, 'uShowWhiteClay'), opts.showWhiteClay ? 1 : 0);
    gl.uniform1i(gl.getUniformLocation(this.baseProg, 'uBlockPickMode'), opts.blockPickMode);
    gl.uniform1i(gl.getUniformLocation(this.baseProg, 'uCutoutSlot'), this.cutoutSlot);
    gl.uniform3fv(
      gl.getUniformLocation(this.baseProg, 'uPalette'),
      new Float32Array(PALETTE_RGB.flat())
    );

    if (opts.uvMode) {
      const aspect = vw / vh;
      const sx = aspect > 1 ? 1.84 / aspect : 1.84;
      const sy = aspect > 1 ? 1.84 : 1.84 * aspect;
      gl.uniform4f(
        gl.getUniformLocation(this.baseProg, 'uUvFrame'),
        sx,
        sy,
        -0.5 * sx,
        -0.5 * sy
      );
      gl.uniform1i(gl.getUniformLocation(this.baseProg, 'uUvTargetSlot'), opts.uvMode.slot);
    } else {
      gl.uniform4f(gl.getUniformLocation(this.baseProg, 'uUvFrame'), 0, 0, 0, 0);
      gl.uniform1i(gl.getUniformLocation(this.baseProg, 'uUvTargetSlot'), -1);
    }

    gl.bindVertexArray(this.meshVao);
    // The previous presentation pass can leave the current render target on a sampler unit.
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, this.whiteMaskTex);
    gl.activeTexture(gl.TEXTURE1);
    gl.bindTexture(gl.TEXTURE_2D, this.whiteMaskTex);
    // Pass 0: accessories + clay/block colors
    gl.uniform1i(gl.getUniformLocation(this.baseProg, 'uPassKind'), 0);
    gl.drawArrays(gl.TRIANGLES, 0, this.vertexCount);

    // Pass 1: real base textures (or proof textures) when not in white clay or block-pick mode
    if (!opts.showWhiteClay && opts.blockPickMode < 0) {
      gl.uniform1i(gl.getUniformLocation(this.baseProg, 'uPassKind'), 1);
      gl.uniform1i(gl.getUniformLocation(this.baseProg, 'uBaseTex'), 0);
      gl.uniform1i(gl.getUniformLocation(this.baseProg, 'uDetailTex'), 1);
      for (const part of opts.meta.parts) {
        if (opts.uvMode && part.slot !== opts.uvMode.slot) continue;
        const baseT = opts.showProof
          ? this.resource(this.proofTex, `proof:${this.proofVersion}:${part.slot}`, () =>
              this.loadImageTexture(
                engineUrl(`/api/texture/proof/${part.slot}?v=${this.proofVersion}`),
                part.is_tiled_cutout ? gl.REPEAT : gl.CLAMP_TO_EDGE, true
              )
            )?.tex
          : this.templateTex.get(part.slot);
        const detT = this.detailTex.get(part.slot);
        if (!baseT || !detT) continue;
        gl.activeTexture(gl.TEXTURE0);
        gl.bindTexture(gl.TEXTURE_2D, baseT);
        gl.activeTexture(gl.TEXTURE1);
        gl.bindTexture(gl.TEXTURE_2D, detT);
        gl.uniform1i(gl.getUniformLocation(this.baseProg, 'uActiveTexSlot'), part.slot);
        gl.drawArrays(gl.TRIANGLES, 0, this.vertexCount);
      }
    }

    // Clear PBR & Pick ping[0]
    gl.bindFramebuffer(gl.FRAMEBUFFER, this.compFbos[0]);
    gl.clearBufferfv(gl.COLOR, 1, [0, 0, 0, 0]);
    gl.clearBufferfv(gl.COLOR, 2, [0, 0, 0, 0]);

    // 3. Composite non-destructive layers + optional Ghost Preview
    let ping = 0;
    let selectedLayerIdx = 0;

    if (!opts.showProof && opts.blockPickMode < 0) {
      const stack = flattenRenderStack(opts.overrideNodes ?? opts.project.nodes);
      const renderList: { node: LayerNode; isGhost: boolean }[] = stack.map((n) => ({
        node: n,
        isGhost: false,
      }));
      if (opts.pendingNode && opts.ghostCursor) {
        const ghost: LayerNode = {
          ...opts.pendingNode,
          camera: [...opts.camera],
          view: '自由轨道',
          x: opts.ghostCursor[0],
          y: opts.ghostCursor[1],
          effective_opacity: (opts.pendingNode.opacity ?? 1) * 0.72,
          scope_chain: opts.activeScope ? [opts.activeScope] : [],
          effective_material: opts.pendingNode.material,
        };
        renderList.push({ node: ghost, isGhost: true });
      }

      gl.disable(gl.DEPTH_TEST);
      gl.useProgram(this.layerProg);
      const bindUnits = [
        'uDstColor',
        'uDstPbr',
        'uDstPick',
        'uWorldTex',
        'uNormalDetailTex',
        'uUvBlockTex',
        'uFaceMaskTex',
        'uArtTex',
        'uPrimaryVis',
        'uMirrorVis',
      ];
      bindUnits.forEach((uName, unit) => {
        gl.uniform1i(gl.getUniformLocation(this.layerProg, uName), unit);
      });

      for (let i = 0; i < renderList.length; i++) {
        const { node, isGhost } = renderList[i];
        const nodeIdx = isGhost ? 0 : i + 1;
        if (!isGhost && node.id === opts.selectedNodeId) {
          selectedLayerIdx = nodeIdx;
        }
        const scopeChain = node.scope_chain || [];
        const scopeEntry = this.getScopeMaskEntry(scopeChain, opts.project.groups);
        const art = node.kind === 'fill_recolor' ? null : this.getLayerArt(node, opts.project);
        if (scopeChain.length > 0 && !scopeEntry) continue;

        const effMat = node.effective_material || node.material || { mode: 'inherit', smoothness: 0.42, metalness: 0 };
        const pbrEnabled = effMat.mode !== 'inherit' ? 1 : 0;
        const isPearl = effMat.mode === 'pearl' ? 1 : 0;

        if (node.kind === 'fill_recolor' && node.color_spec) {
          const cs = node.color_spec;
          const nxt = 1 - ping;
          gl.bindFramebuffer(gl.FRAMEBUFFER, this.compFbos[nxt]);
          gl.viewport(0, 0, vw, vh);

          this.bindLayerCommonTextures(ping, scopeEntry ? scopeEntry.tex : this.whiteMaskTex);
          gl.uniform1i(gl.getUniformLocation(this.layerProg, 'uLayerKind'), 1);
          gl.uniform1f(gl.getUniformLocation(this.layerProg, 'uNodeIndex'), nodeIdx);
          gl.uniform1i(gl.getUniformLocation(this.layerProg, 'uUseFaceMask'), scopeEntry ? 1 : 0);
          gl.uniform1i(gl.getUniformLocation(this.layerProg, 'uRecolorMode'), RECOLOR_INDEX[cs.mode] ?? 0);
          gl.uniform3fv(gl.getUniformLocation(this.layerProg, 'uTargetColor'), hexToRgb01(cs.target_color));
          gl.uniform3fv(gl.getUniformLocation(this.layerProg, 'uSampleColor'), hexToRgb01(cs.sample_color));
          gl.uniform1f(gl.getUniformLocation(this.layerProg, 'uTolerance'), cs.tolerance);
          gl.uniform1f(gl.getUniformLocation(this.layerProg, 'uStrength'), cs.strength);
          gl.uniform1i(gl.getUniformLocation(this.layerProg, 'uPreserveShading'), cs.preserve_shading ? 1 : 0);
          gl.uniform3f(gl.getUniformLocation(this.layerProg, 'uHslShift'), cs.hue_shift, cs.saturation, cs.lightness);
          gl.uniform1f(gl.getUniformLocation(this.layerProg, 'uOpacity'), node.effective_opacity ?? node.opacity);
          gl.uniform1i(gl.getUniformLocation(this.layerProg, 'uBlendMode'), BLEND_INDEX[node.blend_mode] ?? 0);
          gl.uniform1f(gl.getUniformLocation(this.layerProg, 'uDetailPreserve'), node.detail_preserve ?? 0);
          gl.uniform4f(
            gl.getUniformLocation(this.layerProg, 'uPbrSpec'),
            effMat.smoothness,
            effMat.metalness,
            pbrEnabled,
            isPearl
          );

          gl.bindVertexArray(this.quadVao);
          gl.drawArrays(gl.TRIANGLES, 0, 3);
          ping = nxt;
          continue;
        }

        // Projected layer
        if (!art) continue;
        const lCam = node.camera || opts.meta.preset_cameras[node.view || '右侧'] || opts.camera;
        const primVis = this.getVisibilityMap(lCam, scopeEntry, false);
        const mirVis = node.mirror ? this.getVisibilityMap(lCam, null, true) : primVis;

        // Re-bind after visibility pass (which changed viewport/program)
        const nxt = 1 - ping;
        gl.bindFramebuffer(gl.FRAMEBUFFER, this.compFbos[nxt]);
        gl.viewport(0, 0, vw, vh);
        gl.disable(gl.DEPTH_TEST);
        gl.useProgram(this.layerProg);

        this.bindLayerCommonTextures(ping, scopeEntry ? scopeEntry.tex : this.whiteMaskTex);
        gl.activeTexture(gl.TEXTURE7);
        gl.bindTexture(gl.TEXTURE_2D, art.tex);
        gl.activeTexture(gl.TEXTURE8);
        gl.bindTexture(gl.TEXTURE_2D, primVis);
        gl.activeTexture(gl.TEXTURE9);
        gl.bindTexture(gl.TEXTURE_2D, mirVis);

        const primMat = buildModelMatrix(lCam, false, this.midline);
        const mirMat = buildModelMatrix(lCam, true, this.midline);
        const pDir = cameraAxes(lCam[0], lCam[1])[2];
        const mDir = [pDir[0], pDir[1], -pDir[2]];
        const dispW = node.width || 200;
        const dispH = node.height || Math.max(1, Math.round((dispW * art.height) / Math.max(1, art.width)));
        const [fStart, fEnd] = node.normal_falloff || [70, 88];
        const cosStart = Math.cos((fStart * Math.PI) / 180);
        const cosEnd = Math.cos((fEnd * Math.PI) / 180);

        gl.uniform1i(gl.getUniformLocation(this.layerProg, 'uLayerKind'), 0);
        gl.uniform1f(gl.getUniformLocation(this.layerProg, 'uNodeIndex'), nodeIdx);
        // When mirrored across vehicle, allow opposite side too if whole/paired
        gl.uniform1i(gl.getUniformLocation(this.layerProg, 'uUseFaceMask'), scopeEntry && !node.mirror ? 1 : 0);
        gl.uniformMatrix4fv(gl.getUniformLocation(this.layerProg, 'uPrimaryMat'), false, primMat);
        gl.uniformMatrix4fv(gl.getUniformLocation(this.layerProg, 'uMirrorMat'), false, mirMat);
        gl.uniform3fv(gl.getUniformLocation(this.layerProg, 'uPrimaryDir'), pDir);
        gl.uniform3fv(gl.getUniformLocation(this.layerProg, 'uMirrorDir'), mDir);
        gl.uniform2f(gl.getUniformLocation(this.layerProg, 'uCenterPos'), node.x ?? 800, node.y ?? 480);
        gl.uniform2f(gl.getUniformLocation(this.layerProg, 'uDisplaySize'), dispW, dispH);
        gl.uniform1f(gl.getUniformLocation(this.layerProg, 'uAngleRad'), ((node.angle ?? 0) * Math.PI) / 180);
        gl.uniform2i(
          gl.getUniformLocation(this.layerProg, 'uFlips'),
          node.flip_x ? 1 : 0,
          node.flip_y ? 1 : 0
        );
        gl.uniform1i(gl.getUniformLocation(this.layerProg, 'uIsTile'), node.kind === 'tile' ? 1 : 0);
        gl.uniform1i(gl.getUniformLocation(this.layerProg, 'uIsMirrored'), node.mirror ? 1 : 0);
        const crop = node.crop || [0, 0, 0, 0];
        const feather = node.feather || [0, 0, 0, 0];
        gl.uniform4f(gl.getUniformLocation(this.layerProg, 'uCropBox'), crop[0], crop[1], crop[2], crop[3]);
        gl.uniform4f(
          gl.getUniformLocation(this.layerProg, 'uFeatherBox'),
          feather[0],
          feather[1],
          feather[2],
          feather[3]
        );
        gl.uniform2f(gl.getUniformLocation(this.layerProg, 'uFalloffCos'), cosEnd, cosStart);
        gl.uniform1f(gl.getUniformLocation(this.layerProg, 'uOpacity'), node.effective_opacity ?? node.opacity);
        gl.uniform1i(gl.getUniformLocation(this.layerProg, 'uBlendMode'), BLEND_INDEX[node.blend_mode] ?? 0);
        gl.uniform1f(gl.getUniformLocation(this.layerProg, 'uDetailPreserve'), node.detail_preserve ?? 0);
        gl.uniform4f(
          gl.getUniformLocation(this.layerProg, 'uPbrSpec'),
          effMat.smoothness,
          effMat.metalness,
          pbrEnabled,
          isPearl
        );

        gl.bindVertexArray(this.quadVao);
        gl.drawArrays(gl.TRIANGLES, 0, 3);
        ping = nxt;
      }
    }

    // 4. Update draft / smart-preview / proposal highlight texture if active
    let highlightScope: string | string[] | null = null;
    let highlightStyle: 0 | 1 | 2 | 3 = 0;
    if (opts.proposalMembers?.length) {
      highlightScope = opts.proposalMembers;
      highlightStyle = 3;
    } else if (
      opts.highlightScope &&
      (Array.isArray(opts.highlightScope) ? opts.highlightScope.length > 0 : Boolean(opts.highlightScope))
    ) {
      highlightScope = opts.highlightScope;
      highlightStyle = opts.highlightStyle ?? 1;
    } else if (opts.comboDraft?.length) {
      highlightScope = opts.comboDraft;
      highlightStyle = 1;
    }

    let activeHighlightStyle = 0;
    if (highlightScope && highlightStyle > 0) {
      const dEntry = this.getScopeMaskEntry([highlightScope], opts.project.groups);
      if (dEntry) {
        activeHighlightStyle = highlightStyle;
        this.draftMaskTex = dEntry.tex;
      }
    }

    // 5. Final Lighting + Specular/Pearl + Hover/Selection Outline Pass onto Default Framebuffer
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    gl.viewport(vx, vy, vw, vh);
    gl.enable(gl.SCISSOR_TEST);
    gl.scissor(vx, vy, vw, vh);
    gl.disable(gl.DEPTH_TEST);

    gl.useProgram(this.presentProg);
    const presentUnits: [string, WebGLTexture | null][] = [
      ['uColorTex', this.colorPing[ping]],
      ['uPbrTex', this.pbrPing[ping]],
      ['uPickTex', this.pickPing[ping]],
      ['uWorldTex', this.worldTex],
      ['uNormalDetailTex', this.normalDetailTex],
      ['uUvBlockTex', this.uvBlockTex],
      ['uDraftMaskTex', activeHighlightStyle > 0 ? this.draftMaskTex : this.whiteMaskTex],
    ];
    presentUnits.forEach(([uName, tex], idx) => {
      gl.activeTexture(gl.TEXTURE0 + idx);
      gl.bindTexture(gl.TEXTURE_2D, tex);
      gl.uniform1i(gl.getUniformLocation(this.presentProg, uName), idx);
    });

    const lightDir = cameraAxes(opts.lightAngles[0], opts.lightAngles[1])[2];
    const viewDir = cameraAxes(opts.camera[0], opts.camera[1])[2];
    gl.uniform1i(gl.getUniformLocation(this.presentProg, 'uIsUvView'), opts.uvMode ? 1 : 0);
    gl.uniform3fv(gl.getUniformLocation(this.presentProg, 'uLightDir'), lightDir);
    gl.uniform3fv(gl.getUniformLocation(this.presentProg, 'uViewDir'), viewDir);
    gl.uniform1f(gl.getUniformLocation(this.presentProg, 'uSelectedLayerIdx'), selectedLayerIdx);
    gl.uniform2i(
      gl.getUniformLocation(this.presentProg, 'uHoveredBlock'),
      opts.hoveredBlock[0],
      opts.hoveredBlock[1]
    );
    gl.uniform1i(gl.getUniformLocation(this.presentProg, 'uBlockPickMode'), opts.blockPickMode);
    gl.uniform1i(gl.getUniformLocation(this.presentProg, 'uHighlightStyle'), activeHighlightStyle);
    gl.uniform1i(gl.getUniformLocation(this.presentProg, 'uHoverStyle'), opts.hoverStyle ?? 0);
    gl.uniform1f(gl.getUniformLocation(this.presentProg, 'uTime'), opts.timeSec ?? 0);

    gl.bindVertexArray(this.quadVao);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
    gl.disable(gl.SCISSOR_TEST);
  }

  private bindLayerCommonTextures(ping: number, maskTex: WebGLTexture): void {
    const gl = this.gl;
    const list = [
      this.colorPing[ping],
      this.pbrPing[ping],
      this.pickPing[ping],
      this.worldTex,
      this.normalDetailTex,
      this.uvBlockTex,
      maskTex,
    ];
    list.forEach((tex, idx) => {
      gl.activeTexture(gl.TEXTURE0 + idx);
      gl.bindTexture(gl.TEXTURE_2D, tex);
    });
  }

  /** Read exact 3D world position, face ID, panel/island ID, material slot, UV, and layer pick under FBO pixel (x, yFromTop). */
  pickAtFboPixel(x: number, yFromTop: number, currentPing = 0): HoveredSurface | null {
    if (!this.gbufferFbo || x < 0 || yFromTop < 0 || x >= this.fboW || yFromTop >= this.fboH) {
      return null;
    }
    const gl = this.gl;
    const glY = this.fboH - 1 - Math.floor(yFromTop);
    const glX = Math.floor(x);

    gl.bindFramebuffer(gl.FRAMEBUFFER, this.gbufferFbo);
    const worldPx = new Float32Array(4);
    gl.readBuffer(gl.COLOR_ATTACHMENT1);
    gl.readPixels(glX, glY, 1, 1, gl.RGBA, gl.FLOAT, worldPx);

    if (worldPx[3] <= 0) {
      gl.bindFramebuffer(gl.FRAMEBUFFER, null);
      return null;
    }

    const uvBlkPx = new Float32Array(4);
    gl.readBuffer(gl.COLOR_ATTACHMENT3);
    gl.readPixels(glX, glY, 1, 1, gl.RGBA, gl.FLOAT, uvBlkPx);

    // Determine slot from triangle face: read attachment 2 or check UV
    // Note: in textured pass attachment 2.w holds detail, so let's read slot or resolve via face!
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    return {
      face: Math.round(worldPx[3]) - 1,
      panelId: Math.round(uvBlkPx[2]),
      islandId: Math.round(uvBlkPx[3]),
      slot: 0,
      uv: [uvBlkPx[0], uvBlkPx[1]],
      world: [worldPx[0], worldPx[1], worldPx[2]],
    };
  }
}
