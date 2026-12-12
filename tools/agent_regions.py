"""Queryable painting regions from the same geometry used by the studio."""
import numpy as np

from projection import block_union
from surface_blocks import KINDS
from uv_map import FACE_NAMES, face_label


def _region_rows(model, kind, material, mesh):
    if kind not in (*KINDS, "材质", "网格"):
        raise ValueError("kind 应为面板、UV岛、材质或网格")
    parts, meshes = model.vehicle.parts, model.meshes
    if material is not None and material not in parts:
        raise ValueError(f"没有此可涂材质：{material}")
    if mesh is not None and mesh not in meshes:
        raise ValueError(f"没有此网格：{mesh}")
    if kind in KINDS:
        level = KINDS.index(kind)
        blocks = model.blocks
        slots, groups, centers, _, _, double_areas, normals = blocks.stats[level]
        ids = blocks.ids[:, level]
        counts = np.bincount(ids[ids >= 0], minlength=len(slots))
        for index, scope in enumerate(blocks.names[level]):
            part, group = parts[slots[index]], meshes[groups[index]]
            if (material is None or part == material) and (mesh is None or group == mesh):
                yield dict(scope=scope, material=part, mesh=group, direction=face_label(normals[index]),
                           center=centers[index].tolist(), area_model_units2=float(double_areas[index] / 2),
                           faces=int(counts[index]))
        return
    paint = model.part >= 0
    if material is not None:
        paint &= model.part == parts.index(material)
    if mesh is not None:
        paint &= model.group == meshes.index(mesh)
    ids, counts = np.unique((model.part if kind == "材质" else model.group)[paint], return_counts=True)
    for index, count in zip(ids, counts):
        name = (parts if kind == "材质" else meshes)[index]
        yield dict(scope=f"{kind}/{name}", faces=int(count))


def list_regions(model, *, kind="面板", material=None, mesh=None, offset=0, limit=50):
    """List exact scopes in deterministic order. Counts refer to paintable faces."""
    if type(offset) is not int or type(limit) is not int or offset < 0 or limit < 1:
        raise ValueError("offset 须为非负整数，limit 须为正整数")
    rows = sorted(_region_rows(model, kind, material, mesh), key=lambda row: row["scope"])
    return dict(total=len(rows), offset=offset, items=rows[offset:offset + limit])


def _adjacent_panels(model, faces):
    """Count shared, two-face geometric edges within a mesh, even across UV seams."""
    paint = np.flatnonzero(model.part >= 0)
    vertices = np.unique(np.round(model.xyz[paint].reshape(-1, 3).astype(float), 5),
                         axis=0, return_inverse=True)[1].reshape(-1, 3)
    start = vertices.ravel()
    end = np.roll(vertices, -1, axis=1).ravel()
    edges = np.column_stack((np.repeat(model.group[paint], 3), np.minimum(start, end), np.maximum(start, end)))
    order = np.lexsort(edges.T[::-1])
    edges = edges[order]
    same = (edges[:-1] == edges[1:]).all(axis=1)
    matched = same & ~np.r_[False, same[:-1]] & ~np.r_[same[1:], False] & (edges[:-1, 1] != edges[:-1, 2])
    left, right = paint[order[:-1][matched] // 3], paint[order[1:][matched] // 3]
    selected = np.zeros(len(model.part), dtype=bool)
    selected[faces] = True
    outside = np.r_[left[~selected[left] & selected[right]], right[selected[left] & ~selected[right]]]
    ids, counts = np.unique(model.blocks.ids[outside, 0], return_counts=True)
    return sorted((dict(scope=model.blocks.names[0][i], shared_edges=int(n)) for i, n in zip(ids, counts)),
                  key=lambda row: (-row["shared_edges"], row["scope"]))


def _mirror(model, scope):
    if isinstance(scope, tuple):
        paired, unpaired, outside = [], [], []
        selected = model.scoped_faces(scope)
        for member in scope:
            twin = model.blocks.counterpart(member)
            if twin is None:
                unpaired.append(member)
            elif not np.isin(model.scoped_faces(twin), selected).all():
                outside.append(dict(source=member, opposite=twin))
            else:
                paired.append(dict(source=member, opposite=twin))
        return dict(status="partial" if paired and (unpaired or outside) else "unique" if paired else "no_pair_in_scope",
                    pairs=paired, no_unique_match=unpaired, outside_group=outside)
    if scope.startswith(("面板/", "UV岛/")):
        twin = model.blocks.counterpart(scope)
        return dict(status="unique" if twin else "no_unique_match", opposite=twin,
                    evidence="双向唯一匹配：同材质、网格、镜像中心、包围盒、面积与法向")
    twin = model.opposite(scope)
    return dict(status="mesh_name_pair" if twin != scope else "projection_plane", opposite=twin,
                evidence="网格名称配对" if twin != scope else "编辑器绕指定中线投影；未逐面验证几何对称")


def describe_region(model, scope):
    """Describe face intersections, physical neighbors, mirror and external UV overlaps."""
    if isinstance(scope, (list, tuple)):
        scope = block_union(scope)
    elif not isinstance(scope, str):
        raise ValueError("scope 应为范围字符串或分块列表")
    all_faces = model.scoped_faces(scope)
    faces = all_faces[model.part[all_faces] >= 0]
    if not len(faces):
        raise ValueError("选区没有可涂表面")
    result = dict(scope=list(scope) if isinstance(scope, tuple) else scope, faces=int(len(faces)))
    for kind, ids, names in (("panels", model.blocks.ids[:, 0], model.blocks.names[0]),
                             ("uv_islands", model.blocks.ids[:, 1], model.blocks.names[1]),
                             ("materials", model.part, ["材质/" + name for name in model.vehicle.parts]),
                             ("meshes", model.group, ["网格/" + name for name in model.meshes])):
        hits, counts = np.unique(ids[faces], return_counts=True)
        result[kind] = sorted((dict(scope=names[i], faces=int(n)) for i, n in zip(hits, counts)),
                              key=lambda row: (-row["faces"], row["scope"]))
    coverage = {}
    for slot in np.unique(model.part[faces]):
        part = model.vehicle.parts[slot]
        local = faces[model.part[faces] == slot]
        total = model.atlas_coverage(slot)
        selected = (total if len(local) == np.count_nonzero(model.part == slot)
                    else model.texel_coverage(local, model.vehicle.size(part)))
        mask = selected > 0
        shared = int(np.count_nonzero(mask & (selected < total)))
        touched = int(np.count_nonzero(mask))
        coverage[part] = dict(texture_size=list(model.vehicle.size(part)), covered_texels=touched,
                              exclusive_texels=touched - shared, shared_with_outside_texels=shared)
    result.update(adjacent_panels=_adjacent_panels(model, faces), uv_coverage=coverage,
                  mirror=_mirror(model, scope))
    return result


def suggest_regions(model, *, direction=None, material=None, mesh=None, limit=10):
    """Rank panels by actual surface area, optionally within a material, mesh or dominant direction."""
    if type(limit) is not int or limit < 1:
        raise ValueError("limit 须为正整数")
    if direction is not None and direction not in dict(FACE_NAMES).values():
        raise ValueError("不支持的朝向：" + str(direction))
    rows = [row for row in _region_rows(model, "面板", material, mesh)
            if direction is None or row["direction"] == direction]
    rows.sort(key=lambda row: (-row["area_model_units2"], row["scope"]))
    return dict(total=len(rows), items=rows[:limit], basis="按面积从大到小排列；朝向取面板面积加权法向的主轴")


def selection_advice(model, scope, groups):
    """Build feasible group choices anchored to the editor's actual selection."""
    if not scope:
        raise ValueError("请先在工作室进入选面模式并点选模型上的部件")
    relations = describe_region(model, scope)
    occupied = np.zeros(len(model.part), dtype=bool)
    active = set(scope if isinstance(scope, list) else [scope])
    selected_faces = model.scoped_faces(block_union(scope) if isinstance(scope, list) else scope)
    suggestions = []
    for name, members in groups.items():
        faces = model.scoped_faces(block_union(members))
        occupied[faces] = True
        if np.intersect1d(faces, selected_faces, assume_unique=True).size:
            suggestions.append(dict(title="沿用已有分区", name=name, members=list(members),
                                    reason="当前选区与这个已命名分区重叠，可以在原分区上添加贴花。"))

    def free(member):
        return not occupied[model.scoped_faces(member)].any()

    if all(item.startswith(("面板/", "UV岛/")) for item in active):
        anchor = sorted(active)
    else:
        # A whole mesh/material can contain thousands of panels. Offer a specific starting patch.
        anchor = next(([r["scope"]] for r in relations["panels"] if free(r["scope"])), [])
    if anchor and all(free(member) for member in anchor):
        shared = sum(row["shared_with_outside_texels"] for row in relations["uv_coverage"].values())
        suggestions.append(dict(title="保留独立分区", members=anchor,
                                reason=f"保留选中的块或部件内的主面板。当前选区有 {shared} 个纹素与区外共用，命名组合烘焙会保护区外。"))
        if set(anchor) == active:
            adjacent = next((r for r in relations["adjacent_panels"]
                             if r["scope"] not in active and free(r["scope"])), None)
            if adjacent:
                suggestions.append(dict(title="把相邻面板并入同一分区", members=anchor + [adjacent["scope"]],
                                        reason=f"该面板与选区共用 {adjacent['shared_edges']} 条网格边，适合跨折角的色带。"))
            twin = relations["mirror"].get("opposite")
            if twin and twin not in active and relations["mirror"]["status"] == "unique" and free(twin):
                suggestions.append(dict(title="组成左右配对分区", members=anchor + [twin],
                                        reason="几何检查找到唯一的对侧面板，可将两侧一起纳入编辑范围。"))
    keys = ("panels", "uv_islands", "materials", "meshes", "adjacent_panels")
    relations["counts"] = {key: len(relations[key]) for key in keys}
    for key in keys:
        relations[key] = relations[key][:24]
    return {"relations": relations, "suggestions": suggestions}


def smart_select_face(model, face: int, groups: dict | None = None):
    """Build instant geometry-driven smart selection schemes anchored to a clicked triangle face."""
    groups = groups or {}
    if not 0 <= face < len(model.part):
        raise ValueError("三角面序号越界")
    slot = int(model.part[face])
    group_idx = int(model.group[face])
    mesh_name = model.meshes[group_idx]
    if slot < 0:
        return {"paintable": False, "face": int(face), "mesh": mesh_name, "plans": []}

    part_name = model.vehicle.parts[slot]
    panel_scope = model.blocks.at(face, "面板")
    island_scope = model.blocks.at(face, "UV岛")
    panel_id, island_id = int(model.blocks.ids[face, 0]), int(model.blocks.ids[face, 1])
    panel_faces = model.scoped_faces(panel_scope)
    island_faces = model.scoped_faces(island_scope)
    slots0, groups0, _, _, _, double_areas0, normals0 = model.blocks.stats[0]
    direction = face_label(normals0[panel_id])
    twin_panel = model.blocks.counterpart(panel_scope) if panel_scope else None
    adjacent = _adjacent_panels(model, panel_faces)

    # Short readable stem for suggested group names
    mesh_short = mesh_name.replace("_dm", "").replace("_body", "")[:18] or part_name

    plans = []
    seen_sigs = set()

    def face_sig(arr):
        if not len(arr):
            return (0, -1, -1, 0)
        return (int(len(arr)), int(arr[0]), int(arr[-1]), int(arr.sum()))

    def add_plan(*, pid: str, kind: str, title: str, badge: str, reason: str,
                 scope, members: list[str], faces_arr, suggested_name: str,
                 suggested_name_en: str = "", meta: dict | None = None,
                 can_combo: bool = True, has_mirror: bool = False, force: bool = False):
        sig = face_sig(faces_arr)
        if not len(faces_arr) or (not force and sig in seen_sigs):
            return
        seen_sigs.add(sig)
        plans.append({
            "id": pid,
            "kind": kind,
            "title": title,
            "badge": badge,
            "reason": reason,
            "scope": scope,
            "members": members,
            "block_count": len(members) if members else 1,
            "face_count": int(len(faces_arr)),
            "suggested_name": suggested_name,
            "suggested_name_en": suggested_name_en or suggested_name,
            "meta": meta or {},
            "can_combo": can_combo,
            "has_mirror": has_mirror,
        })

    dir_en_map = {
        "顶面": "top",
        "底面": "bottom",
        "左侧面": "left",
        "右侧面": "right",
        "前向面": "front",
        "后向面": "rear",
        "斜面": "sloped",
    }
    dir_en = dir_en_map.get(direction, "side")

    # 1. Existing saved group overlapping clicked panel
    for gname, gmembers in groups.items():
        try:
            gfaces = model.scoped_faces(block_union(gmembers))
        except ValueError:
            continue
        if np.intersect1d(gfaces, panel_faces, assume_unique=True).size:
            add_plan(
                pid=f"group:{gname}",
                kind="existing_group",
                title=f"沿用已有分区「{gname}」",
                badge="已有分区",
                reason=f"点击处已属于命名分区「{gname}」（含 {len(gmembers)} 块），可直接复用。",
                scope=f"组合/{gname}",
                members=list(gmembers),
                faces_arr=gfaces,
                suggested_name=gname,
                suggested_name_en=gname,
                meta={"group_name": gname, "member_count": len(gmembers)},
                can_combo=True,
                force=True,
            )

    # 2. Symmetric mirror pair (left + right matching panels)
    if twin_panel and twin_panel != panel_scope:
        pair_members = [panel_scope, twin_panel]
        pair_faces = model.scoped_faces(block_union(pair_members))
        add_plan(
            pid="mirror_pair",
            kind="mirror_pair",
            title="左右对称双侧面板",
            badge="对称配对",
            reason="几何检测到唯一对侧镜像块，一次同时涂装左右两侧相同装甲板。",
            scope=pair_members,
            members=pair_members,
            faces_arr=pair_faces,
            suggested_name=f"{mesh_short}_对称侧板",
            suggested_name_en=f"{mesh_short}_mirror_pair",
            meta={"mesh": mesh_name, "direction": direction},
            can_combo=True,
            has_mirror=True,
        )

    # 3. Same mesh + same dominant facing direction cluster (e.g. entire turret side / side skirt)
    same_side_ids = [
        idx for idx in np.flatnonzero((slots0 == slot) & (groups0 == group_idx)).tolist()
        if face_label(normals0[idx]) == direction
    ]
    if len(same_side_ids) > 1:
        same_side_ids.sort(key=lambda idx: (-float(double_areas0[idx]), idx))
        if panel_id not in same_side_ids[:48]:
            capped = [panel_id] + same_side_ids[:47]
        else:
            capped = same_side_ids[:48]
        side_members = [model.blocks.names[0][idx] for idx in capped]
        side_faces = model.scoped_faces(block_union(side_members))
        add_plan(
            pid="same_side",
            kind="same_side",
            title=f"同部件「{direction}」整面片区",
            badge="同向联选",
            reason=f"合并「{mesh_name}」中所有朝向「{direction}」的 {len(side_members)} 块面板，适合整侧色带或大图。",
            scope=side_members,
            members=side_members,
            faces_arr=side_faces,
            suggested_name=f"{mesh_short}_{direction}",
            suggested_name_en=f"{mesh_short}_{dir_en}",
            meta={"mesh": mesh_name, "direction": direction, "panel_count": len(side_members)},
            can_combo=True,
        )

    # 4. Strongly edge-adjacent panels (smooth wrap across creases)
    if adjacent:
        top_edges = adjacent[0]["shared_edges"]
        chosen_adj = [row for row in adjacent if row["shared_edges"] >= max(2, top_edges // 4)][:5]
        if not chosen_adj:
            chosen_adj = adjacent[:2]
        adj_members = [panel_scope] + [row["scope"] for row in chosen_adj]
        adj_faces = model.scoped_faces(block_union(adj_members))
        add_plan(
            pid="adjacent_expand",
            kind="adjacent_expand",
            title="当前面板 + 共边相邻延展",
            badge="共边延展",
            reason=f"纳入与当前面物理共边的 {len(chosen_adj)} 块相邻装甲，适合跨折角无缝过渡。",
            scope=adj_members,
            members=adj_members,
            faces_arr=adj_faces,
            suggested_name=f"{mesh_short}_相邻延展",
            suggested_name_en=f"{mesh_short}_adjacent",
            meta={"mesh": mesh_name, "neighbor_count": len(chosen_adj)},
            can_combo=True,
        )

    # 5. Complete UV Island (no mid-island seam cuts)
    island_same_as_panel = face_sig(island_faces) == face_sig(panel_faces)
    if not island_same_as_panel:
        add_plan(
            pid="uv_island",
            kind="uv_island",
            title="完整 UV 贴图岛",
            badge="无接缝切边",
            reason="沿 2D 贴图自然连通边界整块选中，避免贴花在 UV 接缝处被裁断。",
            scope=island_scope,
            members=[island_scope],
            faces_arr=island_faces,
            suggested_name=f"{mesh_short}_UV岛",
            suggested_name_en=f"{mesh_short}_uv_island",
            meta={"mesh": mesh_name},
            can_combo=True,
        )

    # 6. Entire unpacked mesh part
    mesh_scope = f"网格/{mesh_name}"
    mesh_faces = model.scoped_faces(mesh_scope)
    mesh_faces = mesh_faces[model.part[mesh_faces] >= 0]
    mesh_panel_ids = np.flatnonzero((slots0 == slot) & (groups0 == group_idx)).tolist()
    mesh_members = [model.blocks.names[0][idx] for idx in mesh_panel_ids] if 0 < len(mesh_panel_ids) <= 48 else []
    add_plan(
        pid="whole_mesh",
        kind="whole_mesh",
        title=f"整个部件网格（{mesh_name}）",
        badge="整件选中",
        reason=f"选中「{mesh_name}」全部 {len(mesh_faces)} 个可涂面，适合整件改色或铺设底纹。",
        scope=mesh_scope,
        members=mesh_members,
        faces_arr=mesh_faces,
        suggested_name=mesh_name,
        suggested_name_en=mesh_name,
        meta={"mesh": mesh_name, "face_count": int(len(mesh_faces))},
        can_combo=bool(mesh_members),
    )

    # 7. Exact single panel (always offer)
    single_note = "（同时也是完整 UV 岛）" if island_same_as_panel else ""
    add_plan(
        pid="single_panel",
        kind="single_panel",
        title=f"仅当前连续面板（{direction}）",
        badge="精准单板",
        reason=f"仅锁定所点的单块连续装甲面{single_note}，不影响周边部件。",
        scope=panel_scope,
        members=[panel_scope],
        faces_arr=panel_faces,
        suggested_name=f"{mesh_short}_{direction}单板",
        suggested_name_en=f"{mesh_short}_{dir_en}_panel",
        meta={"mesh": mesh_name, "direction": direction, "same_as_island": island_same_as_panel},
        can_combo=True,
        force=True,
    )

    return {
        "paintable": True,
        "face": int(face),
        "slot": slot,
        "part": part_name,
        "mesh": mesh_name,
        "direction": direction,
        "panel_id": panel_id,
        "island_id": island_id,
        "panel_scope": panel_scope,
        "island_scope": island_scope,
        "mirror_panel": twin_panel,
        "adjacent_count": len(adjacent),
        "plans": plans,
    }
