"""Unified atomic operations engine for vehicle-studio-3 (shared 1:1 by GUI, Live Agent, and Offline MCP)."""
from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import numpy as np

from parametric_art import render_shape_layer, render_text_layer
from project_v3 import (
    PROJECTED_KINDS,
    find_node,
    iter_nodes,
    new_id,
    normalize_node,
    register_asset_file,
    relink_asset,
    resolve_scope_chain_faces,
    validate_v3,
)
from projection import CANVAS, ROOT, VIEWS, Model, block_union


def _resolve_target_scope(op: dict[str, Any], project: dict[str, Any], model: Model) -> Any:
    if "group" in op and "scope" in op:
        raise ValueError("请仅指定 scope 或 group 之一")
    if "group" in op:
        gname = op["group"]
        if not isinstance(gname, str) or gname not in project.get("groups", {}):
            raise ValueError(f"项目中找不到命名分区：{gname}")
        scope: Any = f"组合/{gname}"
    else:
        scope = op.get("scope", "")
    faces, _ = resolve_scope_chain_faces(model, [scope] if scope else [], project.get("groups", {}))
    if not len(faces):
        raise ValueError("该目标范围没有可涂表面")
    return scope


def _auto_place_camera_and_center(node: dict[str, Any], project: dict[str, Any], model: Model,
                                  view: str, auto_center: bool) -> None:
    if view not in VIEWS:
        raise ValueError(f"view 须为预设视角 {list(VIEWS)} 之一")
    groups = project.get("groups", {})
    scope = node.get("scope", "")
    raw_scope: Any = ""
    if isinstance(scope, str) and scope.startswith("组合/") and scope[3:] in groups:
        raw_scope = tuple(groups[scope[3:]])
    elif isinstance(scope, list):
        raw_scope = block_union(scope)
    elif isinstance(scope, str):
        raw_scope = scope

    cam = model.fitted(view, raw_scope)
    node["view"] = view
    node["camera"] = [round(float(v), 5) for v in cam]
    if auto_center:
        _, faces, _ = model.view(cam, raw_scope)
        rows, cols = np.nonzero((faces >= 0) & (model.part[faces] >= 0))
        if not len(cols):
            raise ValueError(f"视角『{view}』下目标表面完全不可见，请更换视角")
        nearest = ((cols - CANVAS[0] // 2) ** 2 + (rows - CANVAS[1] // 2) ** 2).argmin()
        node["x"] = int(cols[nearest])
        node["y"] = int(rows[nearest])


def _insert_into_parent(project: dict[str, Any], node: dict[str, Any],
                        parent_id: str | None = None, position: int | None = None) -> None:
    if parent_id:
        found = find_node(project["nodes"], parent_id)
        if not found or found[0]["kind"] != "folder":
            raise ValueError(f"找不到目标文件夹节点：{parent_id}")
        container = found[0]["children"]
    else:
        container = project["nodes"]
    if position is None or position >= len(container):
        container.append(node)
    else:
        container.insert(max(0, int(position)), node)


def _locate_by_id_or_index(project: dict[str, Any], op: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]], int]:
    if "id" in op:
        found = find_node(project["nodes"], str(op["id"]))
        if not found:
            raise ValueError(f"找不到图层节点 ID：{op['id']}")
        return found
    if "index" in op:
        idx = op["index"]
        if type(idx) is not int or not 0 <= idx < len(project["nodes"]):
            raise ValueError(f"顶层图层序号越界：{idx}")
        return project["nodes"][idx], project["nodes"], idx
    raise ValueError("请提供目标节点的 id 或顶层 index")


def apply_single_v3_op(op: dict[str, Any], project: dict[str, Any], model: Model,
                       bundle_dir: Path | None = None) -> str | None:
    """Apply one v3 (or backward-compatible v2) operation in-place; returns touched node_id if any."""
    if not isinstance(op, dict) or "op" not in op:
        raise ValueError("每项操作必须包含 op 字段")
    action = op["op"]
    groups = project.setdefault("groups", {})
    tuple_groups = {k: block_union(v) for k, v in groups.items()}

    if action == "create_group":
        name = str(op.get("name", "")).strip()
        if not name or name != op.get("name") or name in groups:
            raise ValueError(f"分区名无效或已存在：{op.get('name')!r}")
        members = block_union(op.get("members", []))
        model.scoped_faces(members)
        if any(model.scopes_overlap(members, other) for other in tuple_groups.values()):
            raise ValueError("新分区与已有命名分区存在重叠表面")
        groups[name] = list(members)
        return None

    if action == "update_group":
        name = str(op.get("name", "")).strip()
        if name not in groups:
            raise ValueError(f"找不到要更新的命名分区：{name}")
        members = block_union(op.get("members", []))
        model.scoped_faces(members)
        if any(model.scopes_overlap(members, other) for k, other in tuple_groups.items() if k != name):
            raise ValueError("更新后的分区与其他命名分区重叠")
        groups[name] = list(members)
        return None

    if action == "delete_group":
        name = str(op.get("name", "")).strip()
        if name not in groups:
            raise ValueError(f"找不到要删除的命名分区：{name}")
        del groups[name]
        for node, _, _ in iter_nodes(project["nodes"]):
            if node.get("scope") == f"组合/{name}":
                node["scope"] = ""
        if project.get("active_group") == name:
            project["active_group"] = None
        return None

    if action == "add_folder":
        scope = _resolve_target_scope(op, project, model) if ("scope" in op or "group" in op) else ""
        folder = normalize_node({
            "id": op.get("id") or new_id("folder"),
            "kind": "folder",
            "name": op.get("name", "新建图层组"),
            "visible": op.get("visible", True),
            "solo": op.get("solo", False),
            "locked": op.get("locked", False),
            "opacity": op.get("opacity", 1.0),
            "blend_mode": op.get("blend_mode", "normal"),
            "detail_preserve": op.get("detail_preserve", 0.0),
            "scope": scope,
            "material": op.get("material"),
            "expanded": True,
            "children": [],
        }, tuple_groups)
        _insert_into_parent(project, folder, op.get("parent_id"), op.get("position"))
        return folder["id"]

    if action in ("add_decal", "add_tile"):
        is_tile = action == "add_tile" or bool(op.get("tile"))
        scope = _resolve_target_scope(op, project, model)
        if "asset_id" in op and op["asset_id"] in project.get("assets", {}):
            asset_id = op["asset_id"]
        elif "asset" in op:
            cand = Path(op["asset"])
            if not cand.is_absolute():
                cand = (ROOT / cand).resolve()
            if not cand.is_file():
                raise ValueError(f"找不到素材文件：{op['asset']}")
            asset_id = register_asset_file(project, cand, bundle_dir=bundle_dir, copy_to_bundle=bundle_dir is not None)
        else:
            raise ValueError(f"{action} 需要提供 asset 或已注册的 asset_id")

        rec = project["assets"][asset_id]
        default_w = min(rec["width"], 3200) if is_tile else 200
        raw_node: dict[str, Any] = {
            "id": op.get("id") or new_id("tile" if is_tile else "decal"),
            "kind": "tile" if is_tile else "decal",
            "name": op.get("name") or Path(rec["name"]).stem,
            "asset_id": asset_id,
            "scope": scope,
            "width": int(op.get("width", default_w)),
            "height": op.get("height"),
            "angle": float(op.get("angle", 0.0)),
            "flip_x": bool(op.get("flip_x", False)),
            "flip_y": bool(op.get("flip_y", False)),
            "mirror": bool(op.get("mirror", False)),
            "opacity": float(op.get("opacity", 0.35 if (is_tile and "opacity" not in op) else 1.0)),
            "blend_mode": op.get("blend_mode", "normal"),
            "detail_preserve": float(op.get("detail_preserve", 0.0)),
            "crop": op.get("crop"),
            "feather": op.get("feather"),
            "normal_falloff": op.get("normal_falloff"),
            "material": op.get("material"),
        }
        if "camera" in op and "x" in op and "y" in op:
            raw_node["view"] = op.get("view", "自由轨道")
            raw_node["camera"] = op["camera"]
            raw_node["x"], raw_node["y"] = float(op["x"]), float(op["y"])
        else:
            view = op.get("view", "右侧")
            has_xy = "x" in op and "y" in op
            _auto_place_camera_and_center(raw_node, project, model, view, auto_center=not has_xy)
            if has_xy:
                raw_node["x"], raw_node["y"] = float(op["x"]), float(op["y"])

        node = normalize_node(raw_node, tuple_groups)
        _check_mirror_valid(node, tuple_groups, model)
        _insert_into_parent(project, node, op.get("parent_id"), op.get("position"))
        return node["id"]

    if action in ("add_text", "add_shape"):
        is_text = action == "add_text"
        scope = _resolve_target_scope(op, project, model)
        spec_key = "text_spec" if is_text else "shape_spec"
        spec = op.get(spec_key, {})
        rendered = render_text_layer(spec) if is_text else render_shape_layer(spec)
        default_w = min(rendered.width, 600)
        raw_node = {
            "id": op.get("id") or new_id("text" if is_text else "shape"),
            "kind": "text" if is_text else "shape",
            "name": op.get("name") or (str(spec.get("text", "文字"))[:16] if is_text else f"几何·{spec.get('shape', 'stripe')}"),
            spec_key: spec,
            "scope": scope,
            "width": int(op.get("width", default_w)),
            "height": op.get("height"),
            "angle": float(op.get("angle", 0.0)),
            "flip_x": bool(op.get("flip_x", False)),
            "flip_y": bool(op.get("flip_y", False)),
            "mirror": bool(op.get("mirror", False)),
            "opacity": float(op.get("opacity", 1.0)),
            "blend_mode": op.get("blend_mode", "normal"),
            "detail_preserve": float(op.get("detail_preserve", 0.0)),
            "crop": op.get("crop"),
            "feather": op.get("feather"),
            "normal_falloff": op.get("normal_falloff"),
            "material": op.get("material"),
        }
        if "camera" in op and "x" in op and "y" in op:
            raw_node["view"] = op.get("view", "自由轨道")
            raw_node["camera"] = op["camera"]
            raw_node["x"], raw_node["y"] = float(op["x"]), float(op["y"])
        else:
            view = op.get("view", "右侧")
            has_xy = "x" in op and "y" in op
            _auto_place_camera_and_center(raw_node, project, model, view, auto_center=not has_xy)
            if has_xy:
                raw_node["x"], raw_node["y"] = float(op["x"]), float(op["y"])

        node = normalize_node(raw_node, tuple_groups)
        _check_mirror_valid(node, tuple_groups, model)
        _insert_into_parent(project, node, op.get("parent_id"), op.get("position"))
        return node["id"]

    if action == "add_fill_recolor":
        scope = _resolve_target_scope(op, project, model)
        node = normalize_node({
            "id": op.get("id") or new_id("recolor"),
            "kind": "fill_recolor",
            "name": op.get("name") or f"调色·{op.get('color_spec', {}).get('mode', 'solid')}",
            "scope": scope,
            "opacity": float(op.get("opacity", 1.0)),
            "blend_mode": op.get("blend_mode", "normal"),
            "detail_preserve": float(op.get("detail_preserve", 0.0)),
            "material": op.get("material"),
            "color_spec": op.get("color_spec", {}),
        }, tuple_groups)
        _insert_into_parent(project, node, op.get("parent_id"), op.get("position"))
        return node["id"]

    if action in ("set_layer", "update_node"):
        target, container, idx = _locate_by_id_or_index(project, op)
        changes = op.get("changes", {})
        if not isinstance(changes, dict) or not changes:
            raise ValueError("changes 必须是非空对象")
        updated = copy.deepcopy(target)
        for k, v in changes.items():
            if k in ("id", "kind", "children"):
                raise ValueError(f"不允许通过 update_node 直接修改结构字段：{k}")
            if k in ("color_spec", "text_spec", "shape_spec", "material") and isinstance(v, dict) and isinstance(updated.get(k), dict):
                merged_sub = dict(updated[k])
                merged_sub.update(v)
                updated[k] = merged_sub
            else:
                updated[k] = v
        if "group" in changes:
            gname = changes["group"]
            if gname not in groups:
                raise ValueError(f"找不到命名分区：{gname}")
            updated["scope"] = f"组合/{gname}"
            updated.pop("group", None)
        norm = normalize_node(updated, tuple_groups)
        if norm["kind"] in PROJECTED_KINDS:
            _check_mirror_valid(norm, tuple_groups, model)
        container[idx] = norm
        return norm["id"]

    if action == "assign_scope":
        target, container, idx = _locate_by_id_or_index(project, op)
        updated = copy.deepcopy(target)
        updated["scope"] = _resolve_target_scope(op, project, model)
        if "view" in op and updated["kind"] in PROJECTED_KINDS:
            _auto_place_camera_and_center(updated, project, model, op["view"], auto_center=True)
        norm = normalize_node(updated, tuple_groups)
        if norm["kind"] in PROJECTED_KINDS:
            _check_mirror_valid(norm, tuple_groups, model)
        container[idx] = norm
        return norm["id"]

    if action == "move_node":
        target, src_container, src_idx = _locate_by_id_or_index(project, op)
        parent_id = op.get("parent_id")
        if parent_id:
            if target["kind"] == "folder" and (target["id"] == parent_id or find_node(target["children"], parent_id)):
                raise ValueError("不能将文件夹移入其自身或子文件夹内")
        popped = src_container.pop(src_idx)
        _insert_into_parent(project, popped, parent_id, op.get("position"))
        return popped["id"]

    if action == "delete_node":
        target, container, idx = _locate_by_id_or_index(project, op)
        container.pop(idx)
        return target["id"]

    if action == "duplicate_node":
        target, container, idx = _locate_by_id_or_index(project, op)
        cloned = copy.deepcopy(target)
        _reassign_ids(cloned)
        cloned["name"] = f"{cloned['name']} 副本"
        container.insert(idx + 1, cloned)
        return cloned["id"]

    if action == "relink_asset":
        relink_asset(project, op["asset_id"], op["path"], bundle_dir=bundle_dir)
        return None

    if action == "set_project_meta":
        for key in ("name", "install_name", "bake_resolution", "texture_format", "active_group"):
            if key in op:
                project[key] = op[key]
        validate_v3(project)
        return None

    if action == "add_bookmark":
        bms = project.setdefault("bookmarks", [])
        bms.append({
            "id": op.get("id") or new_id("bm"),
            "name": str(op.get("name") or f"机位 {len(bms) + 1}"),
            "camera": list(op["camera"]),
        })
        validate_v3(project)
        return None

    if action == "delete_bookmark":
        bm_id = op.get("id")
        project["bookmarks"] = [b for b in project.get("bookmarks", []) if b["id"] != bm_id]
        return None

    if action == "add_snapshot":
        snaps = project.setdefault("snapshots", [])
        snaps.append({
            "id": op.get("id") or new_id("snap"),
            "name": str(op.get("name") or f"快照 {len(snaps) + 1}"),
            "nodes": copy.deepcopy(project["nodes"]),
        })
        validate_v3(project)
        return None

    raise ValueError(f"不支持的操作类型：{action}")


def _reassign_ids(node: dict[str, Any]) -> None:
    node["id"] = new_id(node["kind"])
    if node["kind"] == "folder":
        for child in node.get("children", []):
            _reassign_ids(child)


def _check_mirror_valid(node: dict[str, Any], tuple_groups: dict[str, tuple[str, ...]], model: Model) -> None:
    if not node.get("mirror"):
        return
    scope = node.get("scope", "")
    if isinstance(scope, str) and scope.startswith("组合/"):
        raw = tuple_groups.get(scope[3:])
    elif isinstance(scope, list):
        raw = block_union(scope)
    else:
        raw = scope
    if model.opposite(raw) is None:
        raise ValueError("该目标范围没有可用的对侧镜像匹配，请先关闭图层镜像或将左右配对分块一并加入组合")


def apply_v3_operations(project: dict[str, Any], operations: list[dict[str, Any]], model: Model,
                        bundle_dir: Path | None = None) -> tuple[dict[str, Any], list[str]]:
    if not isinstance(operations, list) or not operations:
        raise ValueError("operations 必须是非空操作数组")
    working = validate_v3(copy.deepcopy(project))
    touched: list[str] = []
    for idx, op in enumerate(operations):
        try:
            nid = apply_single_v3_op(op, working, model, bundle_dir=bundle_dir)
            if nid:
                touched.append(nid)
        except Exception as exc:
            raise ValueError(f"operations[{idx}] ({op.get('op')})：{exc}") from exc
    return validate_v3(working), touched
