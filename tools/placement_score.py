"""Multi-view clean-surface, occlusion, UV-seam, and readability scorer ('脸放在净面，衣摆可以过缝')."""
from __future__ import annotations

import math
from typing import Any

import numpy as np

from agent_regions import suggest_regions
from project_v3 import resolve_scope_chain_faces
from projection import CANVAS, VIEWS, Model, camera_axes


OBLIQUE_COMPANIONS: dict[str, tuple[str, ...]] = {
    "右侧": ("右前斜视",),
    "左侧": ("左后斜视",),
    "车首": ("右前斜视",),
    "车尾": ("左后斜视",),
    "车顶": ("右前斜视", "左后斜视"),
    "右前斜视": ("右侧", "车首"),
    "左后斜视": ("左侧", "车尾"),
}


def score_placement(
    model: Model,
    *,
    scope: Any = "",
    groups: dict[str, Any] | None = None,
    view: str = "右侧",
    camera: list[float] | tuple[float, ...] | None = None,
    x: float | None = None,
    y: float | None = None,
    width: float = 240.0,
    height: float = 240.0,
    angle: float = 0.0,
    focus_box: list[float] | tuple[float, float, float, float] = (0.25, 0.10, 0.75, 0.48),
    bake_resolution: str = "native",
) -> dict[str, Any]:
    """Quantify surface cleanliness, occlusion, UV seam intrusion, shared texels, and texel resolution."""
    groups = groups or {}
    scope_chain = [scope] if scope else []
    scoped_faces, protect_shared = resolve_scope_chain_faces(model, scope_chain, groups)
    if not len(scoped_faces):
        raise ValueError("目标范围没有可涂表面")

    # Resolve camera
    if camera is None:
        raw_scope: Any = ""
        if isinstance(scope, str) and scope.startswith("组合/") and scope[3:] in groups:
            raw_scope = tuple(groups[scope[3:]])
        elif isinstance(scope, (list, tuple)):
            raw_scope = tuple(scope)
        elif isinstance(scope, str):
            raw_scope = scope
        cam = model.fitted(view if view in VIEWS else "右侧", raw_scope)
    else:
        cam = tuple(float(v) for v in camera)

    # Full-vehicle assembled view (with occluders!) vs scoped view
    _, assembled_faces, _ = model.view(cam, "")
    scoped_mask_bool = np.isin(assembled_faces, scoped_faces)

    if x is None or y is None:
        ys, xs = np.nonzero(scoped_mask_bool)
        if not len(xs):
            return {
                "overall_score": 0.0,
                "valid": False,
                "warnings": ["当前机位下目标分区完全被其他部件遮挡或背对镜头"],
                "recommendations": ["切换投影视角，或进入局部部件隔离观察"],
            }
        nearest = ((xs - CANVAS[0] / 2) ** 2 + (ys - CANVAS[1] / 2) ** 2).argmin()
        cx, cy = float(xs[nearest]), float(ys[nearest])
    else:
        cx, cy = float(x), float(y)

    # Sample grid across decal box and focus_box (e.g. character's face or text core)
    gx = np.linspace(-0.5, 0.5, 48)
    gy = np.linspace(-0.5, 0.5, 48)
    uu, vv = np.meshgrid(gx, gy)  # local [-0.5..0.5]
    rad = math.radians(angle)
    cos_a, sin_a = math.cos(rad), math.sin(rad)
    dx = (uu * width) * cos_a + (vv * height) * sin_a
    dy = -(uu * width) * sin_a + (vv * height) * cos_a
    px = np.rint(cx + dx).astype(int)
    py = np.rint(cy + dy).astype(int)
    in_canvas = (px >= 0) & (px < CANVAS[0]) & (py >= 0) & (py < CANVAS[1])

    u01, v01 = uu + 0.5, vv + 0.5
    fx0, fy0, fx1, fy1 = focus_box
    in_focus = (u01 >= fx0) & (u01 <= fx1) & (v01 >= fy0) & (v01 <= fy1)

    hit_faces = np.full(px.shape, -1, dtype=np.int32)
    hit_faces[in_canvas] = assembled_faces[py[in_canvas], px[in_canvas]]
    valid_body = in_canvas & (hit_faces >= 0) & np.isin(hit_faces, scoped_faces)
    occluded_by_other = in_canvas & (hit_faces >= 0) & ~np.isin(hit_faces, scoped_faces)

    body_vis = float(valid_body.mean())
    focus_total = max(1, int(np.count_nonzero(in_focus)))
    focus_valid = valid_body & in_focus
    focus_vis = float(np.count_nonzero(focus_valid) / focus_total)
    focus_occluded = float(np.count_nonzero(occluded_by_other & in_focus) / focus_total)

    # Normal flatness & grazing incidence inside focus_box
    yaw, pitch = cam[:2]
    proj_dir = camera_axes(yaw, pitch)[2]
    if np.any(focus_valid):
        f_ids = hit_faces[focus_valid]
        f_normals = model.normal[f_ids]
        cos_inc = np.abs(f_normals @ proj_dir)
        mean_cos = float(cos_inc.mean())
        # Align normals to hemisphere facing proj_dir to measure bump/hatch variance
        signs = np.where((f_normals @ proj_dir) >= 0, 1.0, -1.0)[:, None]
        aligned = f_normals * signs
        normal_std = float(np.linalg.norm(aligned.std(axis=0)))
        flatness = float(np.clip(1.0 - normal_std * 2.2, 0.0, 1.0) * np.clip((mean_cos - 0.25) / 0.65, 0.0, 1.0))

        # UV island continuity inside focus_box ("脸放在净面，衣摆可以过缝")
        islands = model.blocks.ids[f_ids, 1]
        uniq_isl, counts_isl = np.unique(islands, return_counts=True)
        dominant_island_ratio = float(counts_isl.max() / len(f_ids))
        focus_island_count = int(len(uniq_isl))
    else:
        mean_cos = 0.0
        flatness = 0.0
        dominant_island_ratio = 0.0
        focus_island_count = 0

    # Shared texels with outside geometry & effective atlas pixel resolution
    touched_faces = np.unique(hit_faces[valid_body])
    shared_ratio = 0.0
    atlas_px_w = 0.0
    if len(touched_faces):
        slots = np.unique(model.part[touched_faces])
        shared_sum, total_sum = 0, 0
        uv_spans = []
        for slot in slots:
            if slot < 0:
                continue
            part = model.vehicle.parts[slot]
            size = model.vehicle.size(part)
            eff_size = (4096, 4096) if (bake_resolution == "4k" and max(size) >= 1024 and max(size) < 4096) else size
            s_faces = touched_faces[model.part[touched_faces] == slot]
            uv_pts = model.uv[s_faces].reshape(-1, 2)
            span = (uv_pts.max(axis=0) - uv_pts.min(axis=0)) * np.array(eff_size)
            uv_spans.append(float(np.hypot(span[0], span[1]) / math.sqrt(2.0)))
            if not protect_shared:
                sel_cov = model.texel_coverage(s_faces, size)
                tot_cov = model.atlas_coverage(slot)
                sel_mask = sel_cov > 0
                shared_sum += int(np.count_nonzero(sel_mask & (sel_cov < tot_cov)))
                total_sum += int(np.count_nonzero(sel_mask))
        if total_sum > 0:
            shared_ratio = shared_sum / total_sum
        if uv_spans:
            atlas_px_w = max(uv_spans)

    # Multi-view companion check
    companion_vis: dict[str, float] = {}
    if np.any(focus_valid):
        focus_face_set = np.unique(hit_faces[focus_valid])
        for comp_view in OBLIQUE_COMPANIONS.get(view, ()):
            _, comp_faces, _ = model.view(comp_view, "")
            vis_faces = np.unique(comp_faces[comp_faces >= 0])
            companion_vis[comp_view] = round(float(np.isin(focus_face_set, vis_faces).mean()), 3)

    # Weighted 0..100 score
    resolution_score = float(np.clip(atlas_px_w / 180.0, 0.2, 1.0)) if atlas_px_w > 0 else 0.0
    exclusive_score = 1.0 - shared_ratio
    score = 100.0 * (
        0.34 * focus_vis
        + 0.22 * flatness
        + 0.18 * dominant_island_ratio
        + 0.10 * body_vis
        + 0.08 * exclusive_score
        + 0.08 * resolution_score
    )

    warnings: list[str] = []
    recommendations: list[str] = []
    if focus_vis < 0.85:
        warnings.append(f"核心区（如五官/字心）可见完整度仅 {focus_vis*100:.0f}%，存在零件遮挡或超出分块边界")
        recommendations.append("平移避开舱盖/外挂件，或将遮挡盖板一并纳入命名组合分区")
    if flatness < 0.72 and focus_vis > 0.3:
        warnings.append(f"核心区表面平整度偏低（{flatness*100:.0f}%），存在折角、铆钉凸件或大掠射角拉伸")
        recommendations.append("微调落点使五官/文字落在主装甲平整面上，让衣摆或底板去跨折角")
    if dominant_island_ratio < 0.90 and focus_island_count > 1:
        warnings.append(f"核心区横跨 {focus_island_count} 个 UV 岛（主岛占比 {dominant_island_ratio*100:.0f}%），接缝穿过关键区")
        recommendations.append("稍微平移或缩放，确保五官/字心完整落在单一 UV 岛内")
    if shared_ratio > 0.02 and not protect_shared:
        warnings.append(f"所触及纹素中有 {shared_ratio*100:.1f}% 与区外其他零件共用，会引起他处串色")
        recommendations.append("将该选区保存为『命名组合分区』或放入绑定分区的文件夹，自动抠除区外共用纹素")
    if 0 < atlas_px_w < 96:
        warnings.append(f"当前贴图分配给该元素的有效宽度仅约 {atlas_px_w:.0f} px，细节或小字可能发糊")
        if bake_resolution == "native":
            recommendations.append("建议将工程烘焙分辨率切换为 4K 超清档位，或适当放大元素宽度")

    return {
        "overall_score": round(float(score), 1),
        "valid": focus_vis > 0.05,
        "center": [round(cx, 1), round(cy, 1)],
        "metrics": {
            "focus_visible_ratio": round(focus_vis, 4),
            "focus_occluded_ratio": round(focus_occluded, 4),
            "body_visible_ratio": round(body_vis, 4),
            "surface_flatness": round(flatness, 4),
            "mean_incidence_cos": round(mean_cos, 4),
            "dominant_uv_island_ratio": round(dominant_island_ratio, 4),
            "focus_uv_islands": focus_island_count,
            "shared_outside_texel_ratio": round(shared_ratio, 4),
            "estimated_atlas_px_width": round(atlas_px_w, 1),
            "companion_views_visibility": companion_vis,
        },
        "warnings": warnings,
        "recommendations": recommendations,
    }


DIRECTION_TO_VIEW = {
    "右侧面": "右侧",
    "左侧面": "左侧",
    "顶面": "车顶",
    "前向面": "车首",
    "后向面": "车尾",
    "底面": "车尾",
}


def recommend_clean_placements(
    model: Model,
    *,
    direction: str = "右侧面",
    material: str | None = None,
    mesh: str | None = None,
    width: float = 240.0,
    height: float = 240.0,
    focus_box: list[float] | tuple[float, float, float, float] = (0.25, 0.10, 0.75, 0.48),
    bake_resolution: str = "native",
    top_k: int = 5,
) -> dict[str, Any]:
    """Scan largest panels facing `direction` and rank them by actual multi-view clean-surface score."""
    candidates = suggest_regions(model, direction=direction, material=material, mesh=mesh, limit=min(16, max(top_k * 3, 8)))
    view = DIRECTION_TO_VIEW.get(direction, "右前斜视")
    scored: list[dict[str, Any]] = []
    for item in candidates["items"]:
        panel_scope = item["scope"]
        # Score as a protected named group ([panel_scope]) so shared texels are accurately accounted for
        report = score_placement(
            model,
            scope=[panel_scope],
            view=view,
            width=width,
            height=height,
            focus_box=focus_box,
            bake_resolution=bake_resolution,
        )
        if report["valid"]:
            scored.append({
                "scope": panel_scope,
                "material": item["material"],
                "mesh": item["mesh"],
                "area_model_units2": item["area_model_units2"],
                "recommended_view": view,
                "recommended_center": report["center"],
                "overall_score": report["overall_score"],
                "metrics": report["metrics"],
                "warnings": report["warnings"],
            })
    scored.sort(key=lambda row: (-row["overall_score"], -row["area_model_units2"]))
    return {
        "direction": direction,
        "view": view,
        "candidates_tested": len(candidates["items"]),
        "recommendations": scored[: max(1, top_k)],
    }
