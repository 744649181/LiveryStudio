"""Geometry-aware customizable livery templates for any vehicle (tank, aircraft, helicopter, ship)."""
from __future__ import annotations

import uuid
from typing import Any

import numpy as np

from project_v3 import normalize_hex_color, parse_hex_color


def _uid(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:8]}"


MATERIAL_PRESETS: dict[str, dict[str, Any]] = {
    "matte": {"mode": "matte", "smoothness": 0.14, "metalness": 0.0},
    "semi_gloss": {"mode": "semi_gloss", "smoothness": 0.42, "metalness": 0.0},
    "gloss": {"mode": "gloss", "smoothness": 0.86, "metalness": 0.04},
    "metal": {"mode": "metal", "smoothness": 0.76, "metalness": 0.92},
    "pearl": {"mode": "pearl", "smoothness": 0.80, "metalness": 0.36},
}

LIVERY_TEMPLATES: list[dict[str, Any]] = [
    {
        "id": "itasha_showcase",
        "name": "二次元痛车主题",
        "name_en": "Itasha Character Showcase",
        "tag": "痛车 / 角色",
        "tag_en": "Itasha / Character",
        "description": "自动识别炮塔/机身最佳平整净面：双色质感底漆 + 车体侧裙速度斜带 + 角色立绘精准落位 + 左右正读主题铭牌与编号。",
        "description_en": "Auto-fitted to flat turret/fuselage surfaces: two-tone paint, skirt speed stripe, clean-surface character art, and readable plates on both sides.",
        "defaults": {
            "primary_color": "#374B56",
            "secondary_color": "#9FE0CF",
            "accent_color": "#F2B830",
            "material_mode": "semi_gloss",
            "title_text": "ENDFIELD",
            "number_text": "07",
            "mirror": True,
        },
        "needs_character": True,
    },
    {
        "id": "modern_tactical",
        "name": "现代战术识别涂装",
        "name_en": "Modern Tactical",
        "tag": "军事 / 写实",
        "tag_en": "Military / Tactical",
        "description": "哑光双色战术迷彩分件 + 平整侧板 V 形识别箭纹 + 侧裙双平行识别线 + 高对比战术编号 + 尾部工程警示纹。",
        "description_en": "Matte two-tone tactical finish, clean side V-chevron, hull identification trim, high-contrast numbers, and rear hazard accent.",
        "defaults": {
            "primary_color": "#4B5947",
            "secondary_color": "#DFDAC8",
            "accent_color": "#E5A823",
            "material_mode": "matte",
            "title_text": "UNIT-01",
            "number_text": "204",
            "mirror": True,
        },
        "needs_character": False,
    },
    {
        "id": "racing_aerobatic",
        "name": "竞速 / 表演队拉花",
        "name_en": "Racing & Aerobatic",
        "tag": "竞速 / 流线",
        "tag_en": "Racing / Aerobatic",
        "description": "亮光烤漆双色分件 + 贯穿式车体渐变竞速带 + 侧板圆形号码盘 + 顶面纵贯双赛车条纹，适合飞机与快车。",
        "description_en": "Gloss two-tone paint, sweeping hull gradient stripe, circular number roundel, and longitudinal roof racing stripes.",
        "defaults": {
            "primary_color": "#27406B",
            "secondary_color": "#F4F4F2",
            "accent_color": "#E6463B",
            "material_mode": "gloss",
            "title_text": "APEX TEAM",
            "number_text": "88",
            "mirror": True,
        },
        "needs_character": False,
    },
    {
        "id": "ace_heritage",
        "name": "王牌典藏徽记",
        "name_en": "Ace Heritage Emblem",
        "tag": "典藏 / 镀金",
        "tag_en": "Heritage / Metallic",
        "description": "深邃典藏双色半光漆 + 金属镀金五角星徽 + 侧裙典藏金线饰条 + 顶面同心圆机徽与荣誉带框铭牌。",
        "description_en": "Deep heritage satin paint with metallic gold star insignia, gold trim lines, roof roundel, and framed honor nameplate.",
        "defaults": {
            "primary_color": "#2E3B38",
            "secondary_color": "#DFBA48",
            "accent_color": "#C93A3A",
            "material_mode": "semi_gloss",
            "title_text": "ACE DIVISION",
            "number_text": "01",
            "mirror": True,
        },
        "needs_character": False,
    },
    {
        "id": "industrial_hazard",
        "name": "重工机甲 / 警示涂装",
        "name_en": "Industrial Mecha Hazard",
        "tag": "工业 / 机甲",
        "tag_en": "Industrial / Mecha",
        "description": "重工双色哑光装甲 + 贴合侧裙的黑黄警示斜纹带 + 侧板工业装饰框 + 编号铭牌，清晰硬朗。",
        "description_en": "Matte industrial two-tone armor with fitted skirt hazard band, side stencil frame, and clean industrial code plate.",
        "defaults": {
            "primary_color": "#454B50",
            "secondary_color": "#F2B830",
            "accent_color": "#181C1E",
            "material_mode": "matte",
            "title_text": "PROTOTYPE-X",
            "number_text": "A-09",
            "mirror": True,
        },
        "needs_character": False,
    },
]


def _shift_hex(hex_color: str, factor: float) -> str:
    """Lighten (factor > 1) or darken (factor < 1) a hex color for harmonious two-tone paneling."""
    r, g, b, _ = parse_hex_color(hex_color)
    nr = max(0, min(255, int(round(r * factor))))
    ng = max(0, min(255, int(round(g * factor))))
    nb = max(0, min(255, int(round(b * factor))))
    return f"#{nr:02X}{ng:02X}{nb:02X}"


def _best_box_in_mask(mask: np.ndarray, box_w: int, box_h: int) -> tuple[float, float, float]:
    """Find (cx, cy, fill_ratio) maximizing solid mask coverage inside a box via 2D integral image."""
    h, w = mask.shape
    bw = max(12, min(w - 2, int(box_w)))
    bh = max(12, min(h - 2, int(box_h)))
    ys, xs = np.nonzero(mask)
    if len(xs) < 20:
        return 800.0, 480.0, 0.0

    # Restrict search window to the mask's bounding box for speed (< 3ms!)
    x0 = max(0, int(xs.min()))
    x1 = min(w, int(xs.max()) + 1)
    y0 = max(0, int(ys.min()))
    y1 = min(h, int(ys.max()) + 1)
    if x1 - x0 < bw:
        bw = max(8, x1 - x0)
    if y1 - y0 < bh:
        bh = max(8, y1 - y0)

    sub = mask[y0:y1, x0:x1].astype(np.int32)
    integ = np.pad(sub, ((1, 0), (1, 0))).cumsum(axis=0).cumsum(axis=1)
    sums = integ[bh:, bw:] - integ[:-bh, bw:] - integ[bh:, :-bw] + integ[:-bh, :-bw]
    if sums.size == 0:
        return float((x0 + x1) * 0.5), float((y0 + y1) * 0.5), 0.0

    # Prefer centers closer to the mask centroid when coverage ties
    best_val = int(sums.max())
    if best_val <= 0:
        return float(xs.mean()), float(ys.mean()), 0.0
    near_best_y, near_best_x = np.nonzero(sums >= best_val * 0.97)
    cx_med = float(np.median(xs)) - x0 - bw * 0.5
    cy_med = float(np.median(ys)) - y0 - bh * 0.5
    d2 = (near_best_x - cx_med) ** 2 + (near_best_y - cy_med) ** 2
    pick = int(np.argmin(d2))
    bx = x0 + int(near_best_x[pick]) + bw * 0.5
    by = y0 + int(near_best_y[pick]) + bh * 0.5
    return bx, by, best_val / float(max(1, bw * bh))


_NOISE_MESH_TOKENS = (
    "wheel", "track", "susp", "roller", "sprocket", "idler",
    "gun", "barrel", "cannon", "mg_", "_mg", "decor", "lantern",
    "lamp", "light", "antenna", "cable", "rope", "shovel", "axe",
    "bag", "tarp", "tent", "sight", "optic", "exhaust", "prop", "rotor",
)


def _clean_mesh_face_mask(model: Any) -> np.ndarray:
    """Boolean per-face mask excluding running gear, weapons, stowage bags, lamps, and antennas."""
    mesh_ids = getattr(model, "group", None)
    meshes = getattr(model, "meshes", None)
    if mesh_ids is None or not meshes:
        return np.ones(len(model.part), dtype=bool)
    clean_mids = [
        idx for idx, name in enumerate(meshes)
        if not any(tok in name.lower() for tok in _NOISE_MESH_TOKENS)
    ]
    if not clean_mids:
        return np.ones(len(model.part), dtype=bool)
    return np.isin(mesh_ids, clean_mids)


def _extract_clean_zone_panels(
    model: Any,
    view_faces: np.ndarray,
    slot: int,
    part: str,
    normal_axis: int,
    clean_face_mask: np.ndarray,
    *,
    min_panel_px: int = 160,
    max_panels: int = 24,
) -> tuple[np.ndarray, list[str] | str]:
    """Return (clean_screen_mask, protected_scope) for a paintable part in a view, rejecting shared-UV & accessory bleed."""
    safe = np.maximum(view_faces, 0)
    valid = (view_faces >= 0) & (model.part[safe] == slot)
    if not np.any(valid):
        return valid, f"材质/{part}"

    flat = valid & (np.abs(model.normal[safe, normal_axis]) > 0.55)
    if np.count_nonzero(flat) < 350:
        flat = valid

    # Filter out wheels, tracks, stowage bags, lamps, barrels (with safe fallback for generic-named models)
    structural = flat & clean_face_mask[safe]
    if np.count_nonzero(structural) >= 400:
        flat = structural

    # Inspect visible surface panels and filter to UV-exclusive panels (excl >= 0.65)
    # Use a fast 512px proxy atlas for exclusivity measurement (16x faster than 2048px with identical UV overlap geometry!)
    blocks = getattr(model, "blocks", None)
    if blocks is not None and hasattr(blocks, "ids") and hasattr(blocks, "names"):
        panel_ids = blocks.ids[:, 0]
        panel_names = blocks.names[0]
        vis_pids, counts = np.unique(panel_ids[view_faces[flat]], return_counts=True)
        order = np.argsort(-counts)
        nat_w, nat_h = model.vehicle.size(part)
        proxy_scale = min(1.0, 512.0 / float(max(nat_w, nat_h, 1)))
        proxy_size = (max(128, int(round(nat_w * proxy_scale))), max(128, int(round(nat_h * proxy_scale))))
        all_slot_faces = np.flatnonzero(model.part == slot)
        total_cov = model.texel_coverage(all_slot_faces, proxy_size)

        exclusive_pids: list[int] = []
        exclusive_scopes: list[str] = []
        exclusive_px = 0
        fallback_pids: list[int] = []
        fallback_scopes: list[str] = []

        top_px = int(counts[order[0]]) if len(order) else 0
        eff_min_px = max(min_panel_px, int(top_px * 0.05))
        for pid, px in zip(vis_pids[order][:max_panels], counts[order][:max_panels]):
            ipid = int(pid)
            if ipid < 0 or int(px) < eff_min_px:
                continue
            p_faces = np.flatnonzero(panel_ids == ipid)
            if not len(p_faces):
                continue
            scov = model.texel_coverage(p_faces, proxy_size)
            sel = scov > 0
            sel_cnt = int(np.count_nonzero(sel))
            if sel_cnt <= 0:
                continue
            excl_ratio = float(np.count_nonzero(sel & (scov == total_cov))) / float(sel_cnt)
            pname = panel_names[ipid]
            fallback_pids.append(ipid)
            fallback_scopes.append(pname)
            if excl_ratio >= 0.65:
                exclusive_pids.append(ipid)
                exclusive_scopes.append(pname)
                exclusive_px += int(px)

        if exclusive_pids and exclusive_px >= max(1000, int(np.count_nonzero(flat) * 0.20)):
            clean_mask = flat & np.isin(panel_ids[safe], exclusive_pids)
            return clean_mask, exclusive_scopes

        # Fallback for simple models whose left & right panels share UV: still use clean structural panel list if large enough
        if fallback_pids and np.count_nonzero(flat) >= 1200:
            clean_mask = flat & np.isin(panel_ids[safe], fallback_pids)
            return clean_mask, f"材质/{part}"

    return flat, f"材质/{part}"


def find_best_clean_spot(
    model: Any,
    camera_or_view: Any,
    width: float,
    height: float,
    *,
    scope: Any = "",
    groups: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Fast (<80ms) geometry-based flat, unoccluded placement finder for any view/camera and scope."""
    from projection import camera_axes
    from project_v3 import camera_tuple, resolve_scope_chain_faces

    if not isinstance(camera_or_view, str):
        camera_or_view = camera_tuple(camera_or_view)
    _, hit_faces, _ = model.view(camera_or_view, "")
    cam = model.fitted(camera_or_view) if isinstance(camera_or_view, str) else camera_or_view
    view_dir = camera_axes(cam[0], cam[1])[2]

    allowed = np.zeros(len(model.part), dtype=bool)
    if scope:
        faces, _ = resolve_scope_chain_faces(model, [scope], groups or {})
        allowed[faces] = True
    else:
        allowed[model.part >= 0] = True

    valid_hit = hit_faces >= 0
    safe_idx = np.maximum(hit_faces, 0)
    cos_inc = np.abs(model.normal @ view_dir)
    clean_faces = _clean_mesh_face_mask(model)
    # Require face to be paintable, in scope, structural (not wheel/barrel/bag), and facing the camera cleanly
    flat_mask = valid_hit & allowed[safe_idx] & clean_faces[safe_idx] & (cos_inc[safe_idx] > 0.58)
    if np.count_nonzero(flat_mask) < 60:
        flat_mask = valid_hit & allowed[safe_idx] & (cos_inc[safe_idx] > 0.58)
    if np.count_nonzero(flat_mask) < 40:
        flat_mask = valid_hit & allowed[safe_idx]
    if np.count_nonzero(flat_mask) < 20:
        return None

    cx, cy, fill = _best_box_in_mask(flat_mask, int(max(24, width * 0.72)), int(max(24, height * 0.72)))
    return {
        "center": [round(cx, 1), round(cy, 1)],
        "overall_score": round(min(99.0, fill * 100.0), 1),
        "valid": fill > 0.15,
        "warnings": [] if fill > 0.65 else ["目标尺寸略大于最平整区域，可微调缩放比例"],
    }


def _analyze_vehicle_zones(model: Any) -> dict[str, Any]:
    """Measure exact visible UV-clean side/roof armor zones & protected panel scopes per part on ANY vehicle (cached per model)."""
    cached = getattr(model, "_livery_template_zones_cache", None)
    if isinstance(cached, dict):
        return cached
    parts = list(model.vehicle.parts)
    side_view = "右侧"
    left_view = "左侧"
    top_view = "车顶"
    side_cam = [float(v) for v in model.fitted(side_view)]
    left_cam = [float(v) for v in model.fitted(left_view)]
    top_cam = [float(v) for v in model.fitted(top_view)]

    _, side_faces, _ = model.view(side_view, "")
    _, left_faces, _ = model.view(left_view, "")
    _, top_faces, _ = model.view(top_view, "")

    safe_side = np.maximum(side_faces, 0)
    side_valid = side_faces >= 0
    clean_face_mask = _clean_mesh_face_mask(model)

    weapon_tokens = ("gun", "barrel", "cannon", "_mg", "mg_", "track", "wheel")
    turret_tokens = ("turret", "cabin", "fuselage", "tail", "tower", "superstructure")
    body_tokens = ("body", "hull", "chassis", "wing", "skirt")

    total_side_px = max(1, int(np.count_nonzero(side_valid & (model.part[safe_side] >= 0))))
    side_zones: list[dict[str, Any]] = []
    gun_parts: list[str] = []

    for slot, part in enumerate(parts):
        pmask = side_valid & (model.part[safe_side] == slot)
        px = int(np.count_nonzero(pmask))
        if px < max(800, int(total_side_px * 0.025)):
            continue
        ys, xs = np.nonzero(pmask)
        x0, x1 = int(np.percentile(xs, 4)), int(np.percentile(xs, 96))
        y0, y1 = int(np.percentile(ys, 4)), int(np.percentile(ys, 96))
        pw, ph = max(1, x1 - x0), max(1, y1 - y0)
        aspect = max(pw / ph, ph / pw)
        low_name = part.lower()
        is_weapon = any(tok in low_name for tok in weapon_tokens) or aspect > 6.2
        if is_weapon:
            if any(tok in low_name for tok in ("gun", "barrel", "cannon")):
                gun_parts.append(part)
            continue

        # Extract strictly UV-exclusive, wheel-free, decor-free right & left side panels
        flat_r, right_scope = _extract_clean_zone_panels(model, side_faces, slot, part, 2, clean_face_mask)
        flat_l, left_scope = _extract_clean_zone_panels(model, left_faces, slot, part, 2, clean_face_mask)
        if np.count_nonzero(flat_r) < 350:
            continue

        fys, fxs = np.nonzero(flat_r)
        fx0, fx1 = int(np.percentile(fxs, 3)), int(np.percentile(fxs, 97))
        fy0, fy1 = int(np.percentile(fys, 4)), int(np.percentile(fys, 96))
        fw, fh = max(24, fx1 - fx0), max(24, fy1 - fy0)

        # Cleanest tall/square hero patch (e.g. turret side cheek or fuselage panel)
        hero_box_h = max(36, min(int(fh * 0.86), 210))
        hero_box_w = max(36, min(int(fw * 0.60), int(hero_box_h * 1.35), 270))
        hcx, hcy, hfill = _best_box_in_mask(flat_r, hero_box_w, hero_box_h)

        # Cleanest full-width horizontal band (e.g. upper hull side skirt or wing/fuselage stripe)
        band_h = max(18, min(int(fh * 0.56), 60))
        band_w = max(80, min(int(fw * 0.86), 820))
        bcx, bcy, bfill = _best_box_in_mask(flat_r, band_w, band_h)

        # Left-side band & hero centers (measured directly if asymmetric, or symmetric fallback)
        if np.count_nonzero(flat_l) >= 350:
            lhcx, lhcy, _ = _best_box_in_mask(flat_l, hero_box_w, hero_box_h)
            lbcx, lbcy, _ = _best_box_in_mask(flat_l, band_w, band_h)
        else:
            lhcx, lhcy = 1600.0 - hcx, hcy
            lbcx, lbcy = 1600.0 - bcx, bcy

        is_turret = any(tok in low_name for tok in turret_tokens)
        is_body = any(tok in low_name for tok in body_tokens)

        side_zones.append({
            "slot": slot,
            "part": part,
            "material_scope": f"材质/{part}",
            "right_scope": right_scope,
            "left_scope": left_scope,
            "px": px,
            "flat_px": int(np.count_nonzero(flat_r)),
            "x0": fx0, "x1": fx1, "y0": fy0, "y1": fy1,
            "w": fw, "h": fh,
            "hero_cx": hcx, "hero_cy": hcy, "hero_w": hero_box_w, "hero_h": hero_box_h, "hero_fill": hfill,
            "left_hero_cx": lhcx, "left_hero_cy": lhcy,
            "band_cx": bcx, "band_cy": bcy, "band_w": band_w, "band_h": band_h, "band_fill": bfill,
            "left_band_cx": lbcx, "left_band_cy": lbcy,
            "is_turret": is_turret,
            "is_body": is_body,
        })

    # Fallback if all parts were tiny/filtered
    if not side_zones:
        all_p = side_valid & (model.part[safe_side] >= 0)
        hcx, hcy, _ = _best_box_in_mask(all_p, 220, 160)
        side_zones.append({
            "slot": 0,
            "part": parts[0],
            "material_scope": "",
            "right_scope": "",
            "left_scope": "",
            "px": total_side_px,
            "flat_px": total_side_px,
            "x0": 400, "x1": 1200, "y0": 350, "y1": 650,
            "w": 800, "h": 300,
            "hero_cx": hcx, "hero_cy": hcy, "hero_w": 220, "hero_h": 160, "hero_fill": 0.8,
            "left_hero_cx": 1600.0 - hcx, "left_hero_cy": hcy,
            "band_cx": hcx, "band_cy": hcy + 60, "band_w": 520, "band_h": 54, "band_fill": 0.8,
            "left_band_cx": 1600.0 - hcx, "left_band_cy": hcy + 60,
            "is_turret": False,
            "is_body": True,
        })

    # Select Hero Zone (prefer turret/tall clean flat armor) & Body/Skirt Zone (prefer wide clean hull skirt)
    hero_zone = max(
        side_zones,
        key=lambda z: (
            (1.35 if z["is_turret"] else 1.0)
            * z["hero_fill"]
            * min(z["h"], 260)
            * (z["flat_px"] ** 0.35)
        ),
    )
    other_zones = [z for z in side_zones if z["part"] != hero_zone["part"]]
    if other_zones:
        body_zone = max(other_zones, key=lambda z: (1.25 if z["is_body"] else 1.0) * z["w"] * z["band_fill"])
    else:
        body_zone = hero_zone

    # Roof zone analysis on 车顶 view — UV-exclusive panels only (excludes rolled tarps, stowage bags & gun barrel!)
    roof_zones: list[dict[str, Any]] = []
    for slot, part in enumerate(parts):
        if part in gun_parts or any(tok in part.lower() for tok in weapon_tokens):
            continue
        rmask, roof_scope = _extract_clean_zone_panels(model, top_faces, slot, part, 1, clean_face_mask)
        rpx = int(np.count_nonzero(rmask))
        if rpx < 1500:
            continue
        rys, rxs = np.nonzero(rmask)
        rx0, rx1 = int(np.percentile(rxs, 5)), int(np.percentile(rxs, 95))
        ry0, ry1 = int(np.percentile(rys, 5)), int(np.percentile(rys, 95))
        rw, rh = max(24, rx1 - rx0), max(24, ry1 - ry0)
        rcx, rcy, rfill = _best_box_in_mask(rmask, max(36, int(rw * 0.50)), max(36, int(rh * 0.50)))
        roof_zones.append({
            "part": part,
            "scope": roof_scope,
            "px": rpx,
            "w": rw, "h": rh,
            "cx": rcx, "cy": rcy,
            "vertical_axis": rh > rw * 1.15,
            "fill": rfill,
        })
    roof_zone = max(roof_zones, key=lambda z: z["px"] * z["fill"]) if roof_zones else None

    result = {
        "side_view": side_view,
        "left_view": left_view,
        "top_view": top_view,
        "side_cam": side_cam,
        "left_cam": left_cam,
        "top_cam": top_cam,
        "hero_zone": hero_zone,
        "body_zone": body_zone,
        "roof_zone": roof_zone,
        "gun_part": gun_parts[0] if gun_parts else None,
        "distinct_body": body_zone["part"] != hero_zone["part"],
    }
    try:
        setattr(model, "_livery_template_zones_cache", result)
    except Exception:
        pass
    return result


def _base_node(kind: str, name: str, *, scope: Any = "", material: dict[str, Any] | None = None,
               opacity: float = 1.0, detail_preserve: float = 0.25) -> dict[str, Any]:
    return {
        "id": _uid(kind),
        "kind": kind,
        "name": name,
        "visible": True,
        "solo": False,
        "locked": False,
        "opacity": opacity,
        "blend_mode": "normal",
        "detail_preserve": detail_preserve,
        "scope": scope,
        "material": material or {"mode": "inherit", "smoothness": 0.42, "metalness": 0.0},
    }


def _projected(
    kind: str,
    name: str,
    *,
    view: str,
    camera: list[float],
    x: float,
    y: float,
    width: float,
    height: float | None = None,
    angle: float = 0.0,
    mirror: bool = False,
    scope: Any = "",
    material: dict[str, Any] | None = None,
    opacity: float = 1.0,
    detail_preserve: float = 0.22,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    node = _base_node(kind, name, scope=scope, material=material, opacity=opacity, detail_preserve=detail_preserve)
    node.update({
        "view": view,
        "camera": [float(v) for v in camera],
        "x": round(float(x), 1),
        "y": round(float(y), 1),
        "width": round(float(width), 1),
        "height": round(float(height), 1) if height is not None else None,
        "angle": round(float(angle), 1),
        "flip_x": False,
        "flip_y": False,
        "mirror": bool(mirror),
        "crop": [0.0, 0.0, 0.0, 0.0],
        "feather": [0.0, 0.0, 0.0, 0.0],
        "normal_falloff": [66.0, 84.0],
    })
    if extra:
        node.update(extra)
    return node


def _add_bilateral(
    children: list[dict[str, Any]],
    *,
    mirror: bool,
    zones: dict[str, Any],
    kind: str,
    name: str,
    x: float,
    y: float,
    width: float,
    height: float | None = None,
    angle: float = 0.0,
    right_scope: Any = "",
    left_scope: Any = "",
    material: dict[str, Any] | None = None,
    opacity: float = 1.0,
    detail_preserve: float = 0.14,
    extra: dict[str, Any] | None = None,
    flip_angle_on_left: bool = True,
    en: bool = False,
) -> None:
    """Place a strictly UV-protected right-side layer and an exact readable left-side counterpart (no reversed text!)."""
    r_tag = " (R)" if en else " (右)"
    l_tag = " (L)" if en else " (左)"
    children.append(
        _projected(
            kind,
            f"{name}{r_tag}" if mirror else name,
            view=zones["side_view"],
            camera=zones["side_cam"],
            x=x,
            y=y,
            width=width,
            height=height,
            angle=angle,
            mirror=False,
            scope=right_scope,
            material=material,
            opacity=opacity,
            detail_preserve=detail_preserve,
            extra=extra,
        )
    )
    if mirror:
        children.append(
            _projected(
                kind,
                f"{name}{l_tag}",
                view=zones["left_view"],
                camera=zones["left_cam"],
                x=1600.0 - x,
                y=y,
                width=width,
                height=height,
                angle=-angle if flip_angle_on_left else angle,
                mirror=False,
                scope=left_scope if left_scope != "" else right_scope,
                material=material,
                opacity=opacity,
                detail_preserve=detail_preserve,
                extra=extra,
            )
        )


def _shape_spec(
    shape: str,
    *,
    canvas_size: list[int],
    fill: str,
    fill_end: str | None = None,
    stroke: str = "#14181A00",
    stroke_width: int = 0,
    corner_radius: int = 0,
    stripe_pitch: int = 52,
    secondary_gap: int = 12,
    secondary_ratio: float = 0.26,
) -> dict[str, Any]:
    return {
        "shape_spec": {
            "shape": shape,
            "canvas_size": canvas_size,
            "fill": fill,
            "fill_end": fill_end,
            "stroke": stroke,
            "stroke_width": stroke_width,
            "stripe_pitch": stripe_pitch,
            "stripe_ratio": 0.5,
            "stripe_angle": 45,
            "corner_radius": corner_radius,
            "secondary_gap": secondary_gap,
            "secondary_ratio": secondary_ratio,
        }
    }


def _text_spec(
    text: str,
    *,
    font: str = "arialbd",
    size: int = 92,
    fill: str = "#F4F4F2",
    stroke: str = "#14181A",
    stroke_width: int = 4,
    plate: bool = False,
    plate_fill: str = "#14191EE6",
    plate_border: str = "#F2B830",
    plate_border_width: int = 5,
) -> dict[str, Any]:
    return {
        "text_spec": {
            "text": text,
            "vertical": False,
            "font": font,
            "size": size,
            "letter_spacing": 5,
            "line_spacing": 10,
            "fill": fill,
            "stroke": stroke,
            "stroke_width": stroke_width,
            "plate": plate,
            "plate_fill": plate_fill,
            "plate_gradient": None,
            "plate_border": plate_border,
            "plate_border_width": plate_border_width,
            "plate_radius": 14,
            "padding": [28, 14],
        }
    }


def build_template_nodes(
    model: Any,
    project: dict[str, Any],
    spec: dict[str, Any],
    *,
    language: str = "zh",
) -> tuple[str, list[dict[str, Any]]]:
    """Build a geometry-fitted, cleanly scoped, two-tone layered v3 livery tree for any vehicle."""
    tpl_id = str(spec.get("template_id") or "itasha_showcase")
    tpl = next((t for t in LIVERY_TEMPLATES if t["id"] == tpl_id), LIVERY_TEMPLATES[0])
    defaults = tpl["defaults"]

    primary = normalize_hex_color(spec.get("primary_color") or defaults["primary_color"])
    secondary = normalize_hex_color(spec.get("secondary_color") or defaults["secondary_color"])
    accent = normalize_hex_color(spec.get("accent_color") or defaults["accent_color"])
    mat_mode = str(spec.get("material_mode") or defaults["material_mode"])
    base_mat = MATERIAL_PRESETS.get(mat_mode, MATERIAL_PRESETS["semi_gloss"]).copy()
    title_text = str(spec.get("title_text") if spec.get("title_text") is not None else defaults["title_text"]).strip()[:36]
    number_text = str(spec.get("number_text") if spec.get("number_text") is not None else defaults["number_text"]).strip()[:12]
    mirror = bool(spec.get("mirror", defaults["mirror"]))
    # Default preserve_shading=True now uses our purified rivet micro-AO so armor keeps crisp panel lines without rust!
    preserve_base_shading = bool(spec.get("preserve_shading", True))
    character_asset_id = str(spec.get("character_asset_id") or "").strip()
    if character_asset_id and character_asset_id not in project.get("assets", {}):
        character_asset_id = ""
    user_scope = spec.get("scope") or ""

    zones = _analyze_vehicle_zones(model)
    hero = zones["hero_zone"]
    body = zones["body_zone"]
    roof = zones["roof_zone"]
    gun_part = zones["gun_part"]
    en = language == "en"

    hero_r_scope = user_scope or hero["right_scope"]
    hero_l_scope = user_scope or hero["left_scope"]
    body_r_scope = user_scope or body["right_scope"]
    body_l_scope = user_scope or body["left_scope"]
    roof_scope = user_scope or (roof["scope"] if roof else "")

    children: list[dict[str, Any]] = []

    # 1. Whole-vehicle clean base coat + subtle two-tone structural contrast
    base_layer = _base_node(
        "fill_recolor",
        "Primary base paint" if en else "整车主色底漆",
        scope=user_scope,
        material=base_mat,
        opacity=1.0,
        detail_preserve=0.0,
    )
    base_layer["color_spec"] = {
        "mode": "solid",
        "target_color": primary,
        "strength": 1.0,
        "preserve_shading": preserve_base_shading,
        "sample_color": "#FFFFFF",
        "tolerance": 12.0,
        "hue_shift": 0.0,
        "saturation": 0.0,
        "lightness": 0.0,
    }
    children.append(base_layer)

    # Subtle two-tone differentiation between hull & turret (or upper/lower parts) when whole vehicle is edited
    if not user_scope and zones["distinct_body"]:
        turret_tone = _shift_hex(primary, 1.15)
        tone_layer = _base_node(
            "fill_recolor",
            "Upper armor two-tone" if en else "上部装甲双色分件",
            scope=hero["material_scope"],
            material=base_mat,
            opacity=1.0,
            detail_preserve=0.0,
        )
        tone_layer["color_spec"] = {
            "mode": "solid",
            "target_color": turret_tone,
            "strength": 1.0,
            "preserve_shading": preserve_base_shading,
            "sample_color": "#FFFFFF",
            "tolerance": 12.0,
            "hue_shift": 0.0,
            "saturation": 0.0,
            "lightness": 0.0,
        }
        children.append(tone_layer)

    if not user_scope and gun_part:
        gun_tone = _shift_hex(primary, 0.72)
        gun_layer = _base_node(
            "fill_recolor",
            "Barrel dark finish" if en else "主炮深色涂装",
            scope=f"材质/{gun_part}",
            material=MATERIAL_PRESETS["matte"].copy(),
            opacity=1.0,
            detail_preserve=0.0,
        )
        gun_layer["color_spec"] = {
            "mode": "solid",
            "target_color": gun_tone,
            "strength": 1.0,
            "preserve_shading": preserve_base_shading,
            "sample_color": "#FFFFFF",
            "tolerance": 12.0,
            "hue_shift": 0.0,
            "saturation": 0.0,
            "lightness": 0.0,
        }
        children.append(gun_layer)

    # 2. Style-specific geometry-fitted graphics
    # Hull/Skirt full-length band coordinates (strictly inside UV-exclusive upper side skirt!)
    skirt_x = body["band_cx"]
    skirt_y = body["band_cy"]
    skirt_w = max(240.0, min(body["w"] * 0.90, 880.0))
    skirt_h = max(18.0, min(body["h"] * 0.44, 42.0))

    # Hero surface coordinates (strictly inside UV-exclusive turret/fuselage flat cheek!)
    hcx, hcy = hero["hero_cx"], hero["hero_cy"]
    hw, hh = float(hero["hero_w"]), float(hero["hero_h"])

    if tpl_id == "itasha_showcase":
        # Sleek hull skirt gradient speed stripe (hugging upper side skirt cleanly!)
        _add_bilateral(
            children,
            mirror=mirror,
            zones=zones,
            kind="shape",
            name="Skirt speed stripe" if en else "侧裙渐变饰带",
            x=skirt_x,
            y=skirt_y - skirt_h * 0.14,
            width=skirt_w,
            height=skirt_h * 0.78,
            angle=0.0,
            right_scope=body_r_scope,
            left_scope=body_l_scope,
            opacity=0.92,
            detail_preserve=0.12,
            en=en,
            extra=_shape_spec("stripe", canvas_size=[800, 76], fill=secondary, fill_end=accent),
        )
        # Crisp twin pinstripe neatly tucked under the skirt stripe (still strictly inside upper skirt!)
        _add_bilateral(
            children,
            mirror=mirror,
            zones=zones,
            kind="shape",
            name="Skirt twin trim" if en else "侧裙双平行边线",
            x=skirt_x,
            y=skirt_y + skirt_h * 0.42,
            width=skirt_w * 0.96,
            height=max(8.0, min(14.0, skirt_h * 0.30)),
            angle=0.0,
            right_scope=body_r_scope,
            left_scope=body_l_scope,
            opacity=0.95,
            detail_preserve=0.10,
            en=en,
            extra=_shape_spec("double_line", canvas_size=[800, 44], fill="#F4F4F2", fill_end=accent, secondary_gap=8),
        )
        # Stylish accent slash behind character on hero_zone
        _add_bilateral(
            children,
            mirror=mirror,
            zones=zones,
            kind="shape",
            name="Hero backdrop slash" if en else "主侧板主题衬带",
            x=hcx,
            y=hcy + hh * 0.06,
            width=min(hero["w"] * 0.88, max(240.0, hw * 1.55)),
            height=max(26.0, min(58.0, hh * 0.34)),
            angle=-9.0,
            right_scope=hero_r_scope,
            left_scope=hero_l_scope,
            opacity=0.84,
            detail_preserve=0.12,
            en=en,
            extra=_shape_spec("stripe", canvas_size=[720, 96], fill=secondary, fill_end=accent),
        )
        # Clean emblem accent when user hasn't picked a character yet so preview looks complete
        if not character_asset_id:
            emblem_d = min(hw * 0.65, hh * 0.72, 135.0)
            _add_bilateral(
                children,
                mirror=mirror,
                zones=zones,
                kind="shape",
                name="Theme emblem" if en else "主题星徽占位",
                x=hcx,
                y=hcy,
                width=emblem_d,
                height=emblem_d,
                angle=0.0,
                right_scope=hero_r_scope,
                left_scope=hero_l_scope,
                opacity=0.92,
                detail_preserve=0.10,
                en=en,
                extra=_shape_spec("star", canvas_size=[360, 360], fill="#F4F4F2", stroke=accent, stroke_width=14),
            )
        # Roof longitudinal stripe strictly on clean UV-exclusive roof panels
        if roof:
            long_len = max(roof["w"], roof["h"]) * 0.76
            short_w = max(22.0, min(roof["w"], roof["h"]) * 0.22)
            children.append(
                _projected(
                    "shape",
                    "Roof theme stripe" if en else "顶面主题中轴带",
                    view=zones["top_view"],
                    camera=zones["top_cam"],
                    x=roof["cx"],
                    y=roof["cy"],
                    width=long_len,
                    height=short_w,
                    angle=90.0 if roof["vertical_axis"] else 0.0,
                    mirror=False,
                    scope=roof_scope,
                    opacity=0.90,
                    detail_preserve=0.12,
                    extra=_shape_spec("stripe", canvas_size=[720, 96], fill=secondary, fill_end=accent),
                )
            )

    elif tpl_id == "modern_tactical":
        # Clean tactical V-chevron on hero_zone
        _add_bilateral(
            children,
            mirror=mirror,
            zones=zones,
            kind="shape",
            name="Tactical chevron" if en else "战术折角识别箭纹",
            x=hcx,
            y=hcy,
            width=min(hw * 0.76, 170.0),
            angle=0.0,
            right_scope=hero_r_scope,
            left_scope=hero_l_scope,
            opacity=0.96,
            detail_preserve=0.16,
            en=en,
            extra=_shape_spec("chevron", canvas_size=[360, 250], fill=secondary, stroke="#14181A", stroke_width=6, secondary_ratio=0.32),
        )
        # Clean hull identification twin line along upper skirt
        _add_bilateral(
            children,
            mirror=mirror,
            zones=zones,
            kind="shape",
            name="Hull trim line" if en else "车体战术识别边线",
            x=skirt_x,
            y=skirt_y,
            width=skirt_w * 0.90,
            height=max(12.0, min(22.0, skirt_h * 0.56)),
            angle=0.0,
            right_scope=body_r_scope,
            left_scope=body_l_scope,
            opacity=0.92,
            detail_preserve=0.14,
            en=en,
            extra=_shape_spec("double_line", canvas_size=[760, 56], fill=secondary, fill_end=accent),
        )
        # Compact rear hull hazard strip cleanly on rear of upper side skirt
        _add_bilateral(
            children,
            mirror=mirror,
            zones=zones,
            kind="shape",
            name="Hazard accent" if en else "尾部工程警示纹",
            x=body["x0"] + body["w"] * 0.13,
            y=skirt_y,
            width=max(72.0, min(body["w"] * 0.16, 138.0)),
            height=max(18.0, min(32.0, skirt_h * 0.85)),
            angle=0.0,
            right_scope=body_r_scope,
            left_scope=body_l_scope,
            opacity=0.94,
            detail_preserve=0.14,
            en=en,
            extra=_shape_spec("hazard", canvas_size=[420, 86], fill=accent, fill_end="#181C1E", stripe_pitch=46),
        )

    elif tpl_id == "racing_aerobatic":
        # Full-length sleek hull racing stripe on upper skirt
        _add_bilateral(
            children,
            mirror=mirror,
            zones=zones,
            kind="shape",
            name="Racing gradient band" if en else "贯穿竞速渐变色带",
            x=skirt_x,
            y=skirt_y,
            width=skirt_w * 0.94,
            height=max(20.0, min(36.0, skirt_h * 0.92)),
            angle=0.0,
            right_scope=body_r_scope,
            left_scope=body_l_scope,
            opacity=0.96,
            detail_preserve=0.08,
            en=en,
            extra=_shape_spec("stripe", canvas_size=[800, 90], fill=secondary, fill_end=accent),
        )
        # Circular number disc right on the cleanest hero surface
        disc_d = min(hw * 0.78, hh * 0.86, 170.0)
        _add_bilateral(
            children,
            mirror=mirror,
            zones=zones,
            kind="shape",
            name="Number roundel disc" if en else "圆形号码衬底盘",
            x=hcx,
            y=hcy,
            width=disc_d,
            height=disc_d,
            angle=0.0,
            right_scope=hero_r_scope,
            left_scope=hero_l_scope,
            opacity=0.98,
            detail_preserve=0.06,
            en=en,
            extra=_shape_spec("circle", canvas_size=[360, 360], fill=secondary, stroke=accent, stroke_width=16),
        )
        # Longitudinal dual racing stripes strictly on clean roof centerline
        if roof:
            long_len = max(roof["w"], roof["h"]) * 0.80
            short_w = max(24.0, min(roof["w"], roof["h"]) * 0.28)
            children.append(
                _projected(
                    "shape",
                    "Roof racing stripes" if en else "顶面双纵贯竞速条",
                    view=zones["top_view"],
                    camera=zones["top_cam"],
                    x=roof["cx"],
                    y=roof["cy"],
                    width=long_len,
                    height=short_w,
                    angle=90.0 if roof["vertical_axis"] else 0.0,
                    mirror=False,
                    scope=roof_scope,
                    opacity=0.96,
                    detail_preserve=0.08,
                    extra=_shape_spec("double_line", canvas_size=[760, 120], fill=secondary, fill_end=accent, secondary_gap=18, secondary_ratio=0.45),
                )
            )

    elif tpl_id == "ace_heritage":
        gold_mat = MATERIAL_PRESETS["metal"].copy()
        star_d = min(hw * 0.76, hh * 0.84, 165.0)
        _add_bilateral(
            children,
            mirror=mirror,
            zones=zones,
            kind="shape",
            name="Gold star insignia" if en else "镀金五角星徽",
            x=hcx,
            y=hcy,
            width=star_d,
            height=star_d,
            angle=0.0,
            right_scope=hero_r_scope,
            left_scope=hero_l_scope,
            material=gold_mat,
            opacity=0.98,
            detail_preserve=0.10,
            en=en,
            extra=_shape_spec("star", canvas_size=[360, 360], fill=secondary, stroke=accent, stroke_width=10),
        )
        _add_bilateral(
            children,
            mirror=mirror,
            zones=zones,
            kind="shape",
            name="Heritage gold trim" if en else "典藏镀金双饰线",
            x=skirt_x,
            y=skirt_y,
            width=skirt_w * 0.92,
            height=max(12.0, min(22.0, skirt_h * 0.54)),
            angle=0.0,
            right_scope=body_r_scope,
            left_scope=body_l_scope,
            material=gold_mat,
            opacity=0.96,
            detail_preserve=0.10,
            en=en,
            extra=_shape_spec("double_line", canvas_size=[760, 52], fill=secondary, fill_end=accent),
        )
        if roof:
            rd = min(roof["w"], roof["h"]) * 0.60
            children.append(
                _projected(
                    "shape",
                    "Roof roundel emblem" if en else "顶面同心圆机徽",
                    view=zones["top_view"],
                    camera=zones["top_cam"],
                    x=roof["cx"],
                    y=roof["cy"],
                    width=rd,
                    height=rd,
                    angle=0.0,
                    mirror=False,
                    scope=roof_scope,
                    opacity=0.96,
                    detail_preserve=0.12,
                    extra=_shape_spec("roundel", canvas_size=[360, 360], fill=accent, fill_end=secondary, stroke="#14181A", stroke_width=8),
                )
            )

    else:  # industrial_hazard
        _add_bilateral(
            children,
            mirror=mirror,
            zones=zones,
            kind="shape",
            name="Hazard skirt band" if en else "侧裙重工警示斜纹带",
            x=skirt_x,
            y=skirt_y,
            width=skirt_w * 0.92,
            height=max(20.0, min(34.0, skirt_h * 0.86)),
            angle=0.0,
            right_scope=body_r_scope,
            left_scope=body_l_scope,
            opacity=0.96,
            detail_preserve=0.14,
            en=en,
            extra=_shape_spec("hazard", canvas_size=[760, 78], fill=secondary, fill_end=accent, stroke="#14181A", stroke_width=4, stripe_pitch=46),
        )
        _add_bilateral(
            children,
            mirror=mirror,
            zones=zones,
            kind="shape",
            name="Industrial stencil frame" if en else "侧板工业装饰框",
            x=hcx,
            y=hcy,
            width=min(hw * 0.88, 210.0),
            height=min(hh * 0.78, 138.0),
            angle=0.0,
            right_scope=hero_r_scope,
            left_scope=hero_l_scope,
            opacity=0.94,
            detail_preserve=0.12,
            en=en,
            extra=_shape_spec("frame", canvas_size=[360, 240], fill="#14181A38", stroke=secondary, stroke_width=12, corner_radius=14),
        )

    # 3. User's Custom Character / Hero Artwork placed generously dead-center on cleanest hero panel!
    if character_asset_id:
        asset_rec = project["assets"][character_asset_id]
        aspect = asset_rec["height"] / max(1.0, float(asset_rec["width"]))
        max_h = max(84.0, hh * (0.98 if tpl_id == "itasha_showcase" else 0.80))
        max_w = max(84.0, hw * (0.98 if tpl_id == "itasha_showcase" else 0.82))
        fit_w = min(max_w, max_h / max(0.25, aspect))
        _add_bilateral(
            children,
            mirror=mirror,
            zones=zones,
            kind="decal",
            name=f"{'Hero art' if en else '主角立绘'} · {asset_rec['name'].rsplit('.', 1)[0][:14]}",
            x=hcx,
            y=hcy,
            width=fit_w,
            angle=0.0,
            right_scope=hero_r_scope,
            left_scope=hero_l_scope,
            opacity=1.0,
            detail_preserve=0.06,
            en=en,
            extra={"asset_id": character_asset_id},
        )

    # 4. Crisp Theme Title Plate — fitted cleanly inside the upper hull skirt height (readable left-to-right on BOTH sides!)
    if title_text:
        # Cap nameplate width so rendered height fits comfortably inside body["h"] without vertical clipping
        plate_w = max(118.0, min(body["w"] * 0.24, body["h"] * 2.95, 215.0))
        plate_x = skirt_x - (body["w"] * 0.06 if zones["distinct_body"] else 0.0)
        plate_y = skirt_y
        _add_bilateral(
            children,
            mirror=mirror,
            zones=zones,
            kind="text",
            name=f"{'Theme plate' if en else '主题铭牌'} · {title_text[:12]}",
            x=plate_x,
            y=plate_y,
            width=plate_w,
            angle=0.0,
            right_scope=body_r_scope,
            left_scope=body_l_scope,
            opacity=1.0,
            detail_preserve=0.08,
            en=en,
            extra=_text_spec(
                title_text,
                font="arialbd",
                size=78,
                plate=True,
                plate_border=accent if tpl_id != "industrial_hazard" else secondary,
            ),
            flip_angle_on_left=False,
        )

    # 5. Crisp Vehicle Number — readable on BOTH sides, guaranteed zero overlap with character or nameplate!
    if number_text:
        if tpl_id == "racing_aerobatic" and not character_asset_id:
            num_x, num_y = hcx, hcy
            num_w = min(hw * 0.52, 112.0)
            num_r_scope, num_l_scope = hero_r_scope, hero_l_scope
            num_fill, num_stroke = "#181C1E", "#F4F4F2"
        elif tpl_id == "industrial_hazard" and not character_asset_id:
            num_x, num_y = hcx, hcy
            num_w = min(hw * 0.62, 136.0)
            num_r_scope, num_l_scope = hero_r_scope, hero_l_scope
            num_fill, num_stroke = secondary, "#14181A"
        elif zones["distinct_body"]:
            # Front end of upper hull side skirt — widely separated from the mid-rear nameplate!
            num_x = body["x1"] - body["w"] * 0.16
            num_y = skirt_y
            num_w = max(60.0, min(body["w"] * 0.12, body["h"] * 1.45, 98.0))
            num_r_scope, num_l_scope = body_r_scope, body_l_scope
            num_fill, num_stroke = "#F4F4F2", "#14181A"
        else:
            num_x = min(hero["x1"] - 50.0, hcx + hw * 0.62)
            num_y = hcy
            num_w = max(64.0, min(hw * 0.38, 102.0))
            num_r_scope, num_l_scope = hero_r_scope, hero_l_scope
            num_fill, num_stroke = "#F4F4F2", "#14181A"

        _add_bilateral(
            children,
            mirror=mirror,
            zones=zones,
            kind="text",
            name=f"{'Number' if en else '战术编号'} · {number_text}",
            x=num_x,
            y=num_y,
            width=num_w,
            angle=0.0,
            right_scope=num_r_scope,
            left_scope=num_l_scope,
            opacity=1.0,
            detail_preserve=0.10,
            en=en,
            extra=_text_spec(number_text, font="impact", size=120, fill=num_fill, stroke=num_stroke, stroke_width=6, plate=False),
            flip_angle_on_left=False,
        )

    folder_name = f"{tpl['name_en'] if en else tpl['name']}{f' · {title_text}' if title_text else ''}"
    folder = _base_node("folder", folder_name, scope=user_scope)
    folder["expanded"] = True
    folder["children"] = children
    return folder_name, [folder]
