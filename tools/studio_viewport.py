"""GPU white-model viewport. The projector and export use the same model-space camera."""
import sys
import colorsys
from collections import OrderedDict
from pathlib import Path

import numpy as np
from PIL import Image

from projection import CANVAS, ROOT, fragments, layer_camera, placement
from surface_blocks import PALETTE

if (ROOT / "work/studio_lib").is_dir():
    sys.path.append(str(ROOT / "work/studio_lib"))
import moderngl as gl


def region_color(index):
    if index < len(PALETTE):
        return PALETTE[index]
    return tuple(round(channel * 255) for channel in colorsys.hsv_to_rgb((index * .618034) % 1, .62, .93))


MESH = """#version 330
in vec3 position;
in vec3 normal;
in vec2 uv;
in float material;
in float mesh;
in vec2 blocks;
in float membership;
uniform int selectionMode;
uniform mat4 transform;
uniform ivec4 scope;
uniform vec4 uvFrame;
out vec3 world;
out vec2 texcoord;
flat out float shade;
flat out int slot;
flat out ivec2 blockIds;
flat out float marked;
void main() {
    world = position;
    texcoord = uv;
    slot = int(material);
    blockIds = ivec2(blocks);
    marked = membership;
    shade = 0.52 + 0.48 * abs(dot(normal, vec3(0.36,0.83,0.42)));
    gl_Position = transform * vec4(position, 1);
    if (uvFrame.x > 0.) gl_Position = vec4(uv * uvFrame.xy + uvFrame.zw, 0., 1.);
    if ((scope.x >= 0 && scope.x != slot) || (scope.y >= 0 && scope.y != int(mesh)) ||
        (scope.z >= 0 && scope.z != blockIds.x) || (scope.w >= 0 && scope.w != blockIds.y) ||
        (selectionMode == 1 && membership < .5))
        gl_Position = vec4(2,2,2,1);
}
"""
BASE = """#version 330
in vec3 world;
in vec2 texcoord;
flat in float shade;
flat in int slot;
flat in ivec2 blockIds;
flat in float marked;
uniform int selectionMode;
uniform sampler2D atlas;
uniform int textured;
uniform ivec2 cutoutSlots;
uniform int blockLevel;
uniform vec4 uvFrame;
uniform vec3 palette[12];
layout(location=0) out vec4 color;
layout(location=1) out int selected;
layout(location=2) out vec4 surface;
layout(location=3) out vec4 mapping;
void main() {
    if (uvFrame.x > 0. && (any(lessThan(texcoord, vec2(0))) || any(greaterThan(texcoord, vec2(1))))) discard;
    bool masked = slot >= 0 && any(equal(ivec2(slot), cutoutSlots));
    if (masked && textured != slot) discard;
    color = vec4(shade * vec3(.945,.953,.937), 1);
    bool available = slot >= 0 && (blockLevel < 0 || marked >= 0.);
    if (blockLevel >= 0 && available)
        color.rgb = (.42 + .58*shade) * palette[blockIds[blockLevel] % 12];
    if (selectionMode == 2 && available)
        color.rgb = marked > .5 ? vec3(1.,.73,.21)*(.72+.28*shade) : color.rgb*.52;
    if (selectionMode == 3 && marked > 0.) {
        int rgb = int(marked);
        color.rgb = vec3(rgb >> 16, (rgb >> 8) & 255, rgb & 255) * ((.42 + .58*shade)/255.);
    }
    if (textured >= 0) {
        if (slot != textured) discard;
        vec4 texel = texture(atlas, texcoord);
        if (masked && texel.a < .5) discard;
        color.rgb = masked ? texel.rgb : mix(color.rgb, texel.rgb, texel.a);
    }
    selected = 0;
    surface = vec4(world, (available ? 1 : -1) * (gl_PrimitiveID + 1));
    mapping = vec4(texcoord, slot, 1);
}
"""
SHADOW = """#version 330
out float face;
void main() { face = float(gl_PrimitiveID + 1); }
"""
QUAD = """#version 330
void main() {
    vec2 corner = vec2((gl_VertexID << 1) & 2, gl_VertexID & 2);
    gl_Position = vec4(corner * 2.0 - 1.0, 0, 1);
}
"""
DECAL = """#version 330
uniform sampler2D surfaces, art, primaryFaces, mirrorFaces;
uniform sampler2D mappings, writable;
uniform int protectedSlot;
uniform mat4 projector, reflection;
uniform vec2 origin;
uniform int number;
uniform bool mirrored;
layout(location=0) out vec4 color;
layout(location=1) out int selected;
vec4 sampleArt(vec4 surface, mat4 matrix, sampler2D visible) {
    vec2 pixel = (matrix * vec4(surface.xyz, 1)).xy;
    vec2 coord = (pixel - origin) / vec2(textureSize(art, 0));
    if (any(lessThan(coord, vec2(0))) || any(greaterThanEqual(coord, vec2(1)))) return vec4(0);
    ivec2 lower = ivec2(floor(pixel - .5));
    for (int y=0; y<=1; ++y) for (int x=0; x<=1; ++x) {
        ivec2 at = lower + ivec2(x,y);
        if (all(greaterThanEqual(at, ivec2(0))) && all(lessThan(at, textureSize(visible,0))) &&
            texelFetch(visible, at, 0).r == surface.w) return texture(art, coord);
    }
    return vec4(0);
}
void main() {
    vec4 surface = texelFetch(surfaces, ivec2(gl_FragCoord.xy), 0);
    if (surface.w <= 0) discard;
    if (protectedSlot >= 0) {
        vec3 coord = texelFetch(mappings, ivec2(gl_FragCoord.xy), 0).xyz;
        ivec2 size = textureSize(writable, 0);
        ivec2 pixel = clamp(ivec2(floor(coord.xy*vec2(size))), ivec2(0), size-1);
        if (int(coord.z) != protectedSlot || texelFetch(writable, pixel, 0).r < .5) discard;
    }
    color = sampleArt(surface, projector, primaryFaces);
    selected = number;
    if (mirrored) {
        vec4 other = sampleArt(surface, reflection, mirrorFaces);
        if (other.a > color.a) { color = other; selected = -number; }
    }
    if (color.a <= 0.001) discard;
}
"""
OUTLINE = """#version 330
uniform isampler2D picks;
uniform int activeLayer;
out vec4 color;
bool selected(ivec2 position) {
    ivec2 size = textureSize(picks, 0);
    return abs(texelFetch(picks, clamp(position, ivec2(0), size-1), 0).r) == activeLayer;
}
void main() {
    ivec2 at = ivec2(gl_FragCoord.xy);
    if (selected(at) || !(selected(at+ivec2(1,0)) || selected(at-ivec2(1,0)) ||
                          selected(at+ivec2(0,1)) || selected(at-ivec2(0,1)))) discard;
    color = vec4(.77,.94,.54,1);
}
"""


class Viewport:
    def __init__(self, model, context=None):
        self.model = model
        self.ctx = context or gl.create_standalone_context(require=330)
        self.ctx.gc_mode = "auto"
        streams = np.empty((*model.xyz.shape[:2], 10), dtype="f4")
        streams[:, :, :3] = model.xyz
        streams[:, :, 3:6] = model.normal[:, None]
        streams[:, :, 6:8] = model.uv
        streams[:, :, 8] = model.part[:, None]
        streams[:, :, 9] = model.group[:, None]
        self.buffer = self.ctx.buffer(streams)
        del streams
        self.block_buffer = self.ctx.buffer(reserve=len(model.part)*3*8)
        self.member_buffer = self.ctx.buffer(reserve=len(model.part)*3*4)
        self.member_key = None
        self.has_blocks = False
        self.base, self.geometry = self.mesh_program(BASE)
        self.base["palette"].write((np.array(PALETTE, dtype="f4") / 255).tobytes())
        self.shadow, self.occluders = self.mesh_program(SHADOW)
        self.decal = self.ctx.program(vertex_shader=QUAD, fragment_shader=DECAL)
        self.quad = self.ctx.vertex_array(self.decal, [])
        self.outline = self.ctx.program(vertex_shader=QUAD, fragment_shader=OUTLINE)
        self.edges = self.ctx.vertex_array(self.outline, [])
        for unit, name in enumerate(("surfaces", "art", "primaryFaces", "mirrorFaces", "mappings", "writable")):
            self.decal[name] = unit
        self.maps, self.images = OrderedDict(), OrderedDict()
        self.writable = OrderedDict()
        self.proofs, self.templates = {}, {}
        self.extra_cutout = -1
        self.targets = OrderedDict()
        self.size = None
        low, high = model.xyz.min((0, 1)), model.xyz.max((0, 1))
        self.center = (low + high) * .5
        self.radius = max(float(np.linalg.norm(high - low)), 1e-4)

    def mesh_program(self, fragment):
        program = self.ctx.program(vertex_shader=MESH, fragment_shader=fragment)
        vao = self.ctx.vertex_array(program, [(self.buffer, "3f 3f 2f 1f 1f", "position", "normal",
                                              "uv", "material", "mesh"), (self.block_buffer, "2f", "blocks"),
                                              (self.member_buffer, "1f", "membership")],
                                    skip_errors=True)
        return program, vao

    def load_blocks(self):
        if not self.has_blocks:
            self.block_buffer.write(np.repeat(self.model.blocks.ids.astype("f4"), 3, axis=0).tobytes())
            self.has_blocks = True

    def clip(self, matrix, size):
        width, height = size
        fit = min(width / CANVAS[0], height / CANVAS[1])
        screen = np.eye(4)
        screen[0, 0], screen[1, 1] = 2*fit/width, 2*fit/height
        screen[0, 3], screen[1, 3] = -CANVAS[0]*fit/width, -CANVAS[1]*fit/height
        screen[2, 2] = -1/self.radius
        screen[2, 3] = (matrix[2, :3] @ self.center + matrix[2, 3]) / self.radius
        return screen @ matrix

    def mesh_view(self, program, matrix, size, scope, marked=None, blocked=(), regions=(), slot=-1):
        program["transform"].write(self.clip(matrix, size).T.astype("f4").tobytes())
        combined = isinstance(scope, tuple)
        membership = scope if combined else marked
        key = membership, blocked, regions
        if key != self.member_key:
            mask = np.zeros(len(self.model.part), dtype="f4")
            if membership:
                mask[self.model.scoped_faces(membership)] = 1
            if blocked:
                mask[self.model.scoped_faces(blocked)] = -1
            for index, region in enumerate(regions):
                red, green, blue = region_color(index)
                mask[self.model.scoped_faces(region)] = red << 16 | green << 8 | blue
            self.member_buffer.write(np.repeat(mask, 3).tobytes())
            self.member_key = key
        program["selectionMode"] = 3 if regions else 1 if combined else 2 if marked is not None else 0
        ids = self.model.scope_ids("" if combined else scope)
        if max(ids[2:]) >= 0:
            self.load_blocks()
        program["scope"] = (slot, *ids[1:]) if slot >= 0 else ids

    def visibility(self, camera, scope, reflected):
        key = (camera, scope, reflected)
        if key not in self.maps:
            face = self.ctx.texture(CANVAS, 1, dtype="f4")
            depth = self.ctx.depth_renderbuffer(CANVAS)
            target = self.ctx.framebuffer([face], depth)
            target.use()
            target.clear()
            self.ctx.enable_only(gl.DEPTH_TEST)
            self.mesh_view(self.shadow, self.model.matrix(camera, reflected), CANVAS, scope)
            self.occluders.render()
            target.release()
            depth.release()
            self.maps[key] = face
            if len(self.maps) > 12:
                self.maps.popitem(last=False)[1].release()
        self.maps.move_to_end(key)
        return self.maps[key]

    def texture(self, image):
        if image.mode != "RGBA":
            image = image.convert("RGBA")
        tex = self.ctx.texture(image.size, 4, image.tobytes())
        tex.repeat_x = tex.repeat_y = False
        return tex

    def artwork(self, layer):
        key = tuple(layer.get(field) for field in ("asset", "width", "angle", "tile", "opacity"))
        if layer.get("tile"):
            key += (layer.get("x", 0), layer.get("y", 0))
        if key not in self.images:
            image, _ = placement(layer)
            self.images[key] = self.texture(image)
            if len(self.images) > 12:
                self.images.popitem(last=False)[1].release()
        self.images.move_to_end(key)
        tex = self.images[key]
        origin = (0, 0) if layer.get("tile") else (round(layer["x"] - tex.width/2),
                                                    round(layer["y"] - tex.height/2))
        return tex, origin

    def set_proofs(self, maps=None, extra_cutout=-1):
        self.proofs = {self.model.vehicle.parts.index(name): self.texture(image)
                       for name, image in (maps or {}).items()}
        self.extra_cutout = extra_cutout
        for slot in (self.model.vehicle.tiled_cutout_slot, extra_cutout):
            if slot in self.proofs:
                self.proofs[slot].repeat_x = self.proofs[slot].repeat_y = True

    def template_texture(self, slot):
        if slot not in self.templates:
            vehicle = self.model.vehicle
            filename = next(name for name in vehicle.files if Path(name).stem == vehicle.parts[slot])
            with Image.open(vehicle.template / filename) as image:
                base = image.convert("RGBA")
                if base.getchannel("A").getextrema() == (0, 0):
                    base.putalpha(255)  # The unpainted template still contains the surface details in RGB.
                self.templates[slot] = self.texture(base)
                if slot == vehicle.tiled_cutout_slot:
                    self.templates[slot].repeat_x = self.templates[slot].repeat_y = True
                self.templates[slot].build_mipmaps()
        return self.templates[slot]

    def resize(self, size):
        if size == self.size:
            return
        if size not in self.targets:
            color = self.ctx.texture(size, 4)
            picks = self.ctx.texture(size, 1, dtype="i4")
            world = self.ctx.texture(size, 4, dtype="f4")
            mapping = self.ctx.texture(size, 4, dtype="f4")
            scene = self.ctx.framebuffer([color, picks, world, mapping], self.ctx.depth_renderbuffer(size))
            self.targets[size] = scene, self.ctx.framebuffer([color, picks]), self.ctx.framebuffer([color])
            if len(self.targets) > 2:
                self.targets.popitem(last=False)
        self.targets.move_to_end(size)
        self.scene, self.composite, self.display = self.targets[size]
        self.picks, self.world, self.mapping = self.scene.color_attachments[1:]
        self.size = size

    def render(self, camera, scope, layers, size, proof=False, selected=None, block_level=-1,
               marked=None, blocked=(), regions=(), *, template_slots=(), uv_frame=None):
        if (not template_slots and not proof and block_level < 0 and not regions and marked is None
                and self.model.vehicle.config.get("community_base")):
            template_slots = range(len(self.model.vehicle.parts))
        self.resize(size)
        self.scene.use()
        self.scene.clear()
        self.display.clear(.108, .137, .157, 1)
        self.scene.use()
        self.ctx.enable_only(gl.DEPTH_TEST)
        self.ctx.depth_func = "<="
        self.base["uvFrame"] = uv_frame if uv_frame is not None else (0, 0, 0, 0)
        self.mesh_view(self.base, self.model.matrix(camera), size, scope, marked, blocked, regions,
                       template_slots[0] if uv_frame is not None else -1)
        if block_level >= 0:
            self.load_blocks()
        self.base["blockLevel"] = block_level
        self.base["textured"] = -1
        cutout = self.model.vehicle.tiled_cutout_slot
        self.base["cutoutSlots"] = (cutout if cutout in (self.proofs if proof else template_slots) else -1,
                                    self.extra_cutout if proof else -1)
        self.geometry.render()
        textures = self.proofs.items() if proof else ((slot, self.template_texture(slot)) for slot in template_slots)
        for slot, texture in textures:
            texture.use(0)
            self.base["textured"] = slot
            self.geometry.render()
        if not proof:
            for index, layer in enumerate(layers):
                target = layer.get("scope", "")
                if scope and not self.model.scopes_overlap(scope, target):
                    twin = self.model.opposite(target) if layer.get("mirror") else None
                    if twin is None or not self.model.scopes_overlap(scope, twin):
                        continue
                self.draw_layer(layer, index + 1)
            if selected is not None:
                self.display.use()
                self.ctx.enable_only(0)
                self.picks.use(0)
                self.outline["activeLayer"] = selected+1
                self.edges.render(vertices=3)
        return Image.frombytes("RGB", size, self.composite.read(components=3, alignment=1))

    def uv_layout(self, scope, size, uv_slot):
        model = self.model
        faces = model.scoped_faces(scope)
        faces = faces[model.part[faces] == uv_slot]
        uv = model.uv[faces]
        low, high = uv.min((0, 1)).clip(0, 1), uv.max((0, 1)).clip(0, 1)
        atlas_size = np.array(model.vehicle.size(model.vehicle.parts[uv_slot]))
        zoom = min(np.array(size) * .92 / np.maximum((high-low) * atlas_size, 1))
        scale = 2 * zoom * atlas_size / size
        offset = -.5 * (low+high) * scale
        screen = (uv * scale + offset + 1) * size / 2
        samples = []
        for tri, x, y, _, _ in fragments(screen, size):
            samples.append(np.column_stack((y * size[0] + x, model.blocks.ids[faces[tri]])))
        # Several distinct surfaces can occupy the very same atlas pixel.
        coverage = np.unique(np.concatenate(samples), axis=0) if samples else np.empty((0, 3), dtype=int)
        return (*scale, *offset), coverage

    def selection_views(self, scope, angles, layers, size, slots, uv_slot, uv_frame, proof, cached_uv=None):
        camera = self.model.fit_camera(*angles, scope)
        render_size = (size[0]*2, size[1]*2)
        views = []
        for frame, materials in ((uv_frame, (uv_slot,)), (None, slots)):
            if frame is not None and cached_uv is not None:
                views.append(cached_uv)
                continue
            image = self.render(camera, scope, layers, render_size, proof, template_slots=materials, uv_frame=frame)
            surface = np.frombuffer(self.world.read(), "f4").reshape(render_size[1], render_size[0], 4)[1::2, 1::2, 3]
            visible = surface > 0
            blocks = np.full((*visible.shape, 2), -1, dtype=np.int32)
            blocks[visible] = self.model.blocks.ids[surface[visible].astype(int)-1]
            views.append((image.resize(size, Image.Resampling.LANCZOS), blocks))
        return views

    def draw_layer(self, layer, number):
        camera = layer_camera(layer)
        scope = layer.get("scope", "")
        twin_scope = self.model.opposite(scope) if layer.get("mirror") else None
        mirrored = twin_scope is not None
        primary = self.visibility(camera, scope, False)
        twin = self.visibility(camera, twin_scope, True) if mirrored else primary
        texture, origin = self.artwork(layer)
        self.composite.use()
        self.ctx.enable_only(gl.BLEND)
        self.ctx.blend_func = gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA
        for unit, item in enumerate((self.world, texture, primary, twin, self.mapping)):
            item.use(unit)
        for name, reflected in (("projector", False), ("reflection", True)):
            self.decal[name].write(self.model.matrix(camera, reflected).T.astype("f4").tobytes())
        self.decal["origin"], self.decal["number"], self.decal["mirrored"] = origin, number, mirrored
        if isinstance(scope, tuple):
            key = scope
            if key not in self.writable:
                masks = self.model.block_masks(key)
                self.writable[key] = {self.model.vehicle.parts.index(name): self.ctx.texture(mask.size, 1, mask.tobytes())
                                      for name, mask in masks.items()}
                if len(self.writable) > 8:
                    for old in self.writable.popitem(last=False)[1].values():
                        old.release()
            self.writable.move_to_end(key)
            for slot, mask in self.writable[key].items():
                mask.use(5)
                self.decal["protectedSlot"] = slot
                self.quad.render(vertices=3)
        else:
            self.decal["protectedSlot"] = -1
            self.quad.render(vertices=3)

    def pick(self, xpos, ypos):
        if self.size is None or not (0 <= xpos < self.size[0] and 0 <= ypos < self.size[1]):
            return None
        pixel = (int(xpos), int(ypos), 1, 1)
        surface = np.frombuffer(self.scene.read(pixel, components=4, attachment=2, dtype="f4"), "f4")
        if surface[3] <= 0:
            return None
        layer = int.from_bytes(self.composite.read(pixel, components=1, attachment=1, dtype="i4"),
                               "little", signed=True)
        return surface[:3], int(surface[3])-1, layer
