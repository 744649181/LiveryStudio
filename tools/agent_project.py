"""Offline JSON project operations for the paint editor. Paths to assets use the studio root."""
import hashlib
import json
import math
import os
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

from projection import CANVAS, ROOT, VIEWS, Model, Vehicle, block_union, read_project, reference


def _snapshot(project):
    raw = Path(project).read_bytes()
    # Validate the same immutable bytes used for the revision, even if the UI saves concurrently.
    with tempfile.TemporaryDirectory() as folder:
        snapshot = Path(folder) / "source.json"
        snapshot.write_bytes(raw)
        data = read_project(snapshot)
    model = Model(Vehicle(data.get("vehicle", "plz05")))
    for layer in data["layers"]:
        model.scoped_faces(layer.get("scope", ""))
    for group in data.get("groups", {}).values():
        model.scoped_faces(group)
    return data, model, hashlib.sha256(raw).hexdigest()


def inspect_project(project):
    data, model, revision = _snapshot(project)
    return {"project": str(Path(project).resolve()), "revision": revision, "vehicle": model.vehicle.config,
            "canvas": list(CANVAS), "layers": [dict(layer, index=i) for i, layer in enumerate(data["layers"])],
            "groups": data.get("groups", {}), "active_group": data.get("active_group")}


def _fields(record, required, allowed=()):
    missing = set(required) - record.keys()
    unknown = record.keys() - set(required) - set(allowed)
    if missing or unknown:
        raise ValueError(f"缺少字段 {sorted(missing)}；未知字段 {sorted(unknown)}")


def _target(op, data, model):
    if ("scope" in op) == ("group" in op):
        raise ValueError("请指定一个 scope 或已保存的 group")
    if "group" in op:
        name = op["group"]
        if not isinstance(name, str) or name not in data.get("groups", {}):
            raise ValueError(f"项目中找不到命名分区：{name}")
        scope = data["groups"][name]
    else:
        scope = op["scope"]
        if not isinstance(scope, str):
            raise ValueError("scope 须为确切的部件 ID 或表示整车的空字符串")
    faces = model.scoped_faces(scope)
    if not (model.part[faces] >= 0).any():
        raise ValueError("该目标没有可涂表面")
    return scope


def _set_properties(layer, changes):
    if not isinstance(changes, dict) or not changes:
        raise ValueError("changes 需要至少一个图层属性")
    _fields(changes, (), ("x", "y", "angle", "width", "mirror", "opacity"))
    for key, value in changes.items():
        if key == "mirror":
            if type(value) is not bool:
                raise ValueError("mirror 须为布尔值")
        elif type(value) not in (int, float) or not math.isfinite(value):
            raise ValueError(f"{key} 须为有限数值")
        elif key == "width" and type(value) is not int:
            raise ValueError("width 须为整数像素")
        elif key == "opacity" and (not layer.get("tile") or not 0 < value <= 1):
            raise ValueError("opacity 仅支持底纹，取值应大于 0 且不超过 1")
    layer.update(changes)


def _fit_layer(layer, model, view, center):
    if not isinstance(view, str) or view not in VIEWS:
        raise ValueError(f"view 应为 {list(VIEWS)} 之一")
    scope = layer["scope"]
    camera = model.fitted(view, scope)
    layer.update(view=view, camera=list(camera))
    if center:
        _, faces, _ = model.view(camera, scope)
        rows, cols = np.nonzero((faces >= 0) & (model.part[faces] >= 0))
        if not len(cols):
            raise ValueError("当前视角没有可见的可涂面，请更换视角")
        nearest = ((cols - CANVAS[0] // 2) ** 2 + (rows - CANVAS[1] // 2) ** 2).argmin()
        layer.update(x=int(cols[nearest]), y=int(rows[nearest]))


def _add_decal(op, data, model):
    _fields(op, ("op", "asset", "view"), ("scope", "group", "x", "y", "width", "angle", "mirror"))
    scope = _target(op, data, model)
    if not isinstance(op["asset"], str) or not (ROOT / op["asset"]).is_file():
        raise ValueError(f"找不到素材：{op['asset']}")
    if ("x" in op) != ("y" in op):
        raise ValueError("x 和 y 需要同时指定，或同时省略以自动落在可涂面上")
    layer = {"asset": reference(ROOT / op["asset"]), "scope": scope, "width": 200, "angle": 0}
    _fit_layer(layer, model, op["view"], center="x" not in op)
    properties = {k: op[k] for k in ("x", "y", "width", "angle", "mirror") if k in op}
    if properties:
        _set_properties(layer, properties)
    data["layers"].append(layer)
    return layer


def _apply(op, data, model):
    if not isinstance(op, dict):
        raise ValueError("每项操作都应是 JSON 对象")
    action = op.get("op")
    if action == "create_group":
        _fields(op, ("op", "name", "members"))
        name = op["name"]
        groups = data.setdefault("groups", {})
        if not isinstance(name, str) or not name.strip() or name != name.strip() or name in groups:
            raise ValueError("分区名必须唯一、非空且无首尾空白")
        if not isinstance(op["members"], list):
            raise ValueError("members 须为当前载具面板或 UV 岛 ID 的数组")
        scope = block_union(op["members"])
        model.scoped_faces(scope)
        if any(model.scopes_overlap(scope, other) for other in groups.values()):
            raise ValueError("分区与已有命名分区占用同一表面")
        groups[name] = scope
        return
    if action == "add_decal":
        layer = _add_decal(op, data, model)
        index = len(data["layers"]) - 1
    elif action in ("set_layer", "assign_scope"):
        index = op.get("index")
        if type(index) is not int or not 0 <= index < len(data["layers"]):
            raise ValueError("index 应为项目内从 0 开始的图层序号")
        layer = data["layers"][index]
        if action == "set_layer":
            _fields(op, ("op", "index", "changes"))
            _set_properties(layer, op["changes"])
        else:
            _fields(op, ("op", "index"), ("scope", "group", "view"))
            layer["scope"] = _target(op, data, model)
            if "view" in op:
                _fit_layer(layer, model, op["view"], center=True)
    else:
        raise ValueError(f"未知操作：{action}")
    if layer.get("mirror") and model.opposite(layer.get("scope", "")) is None:
        raise ValueError("该目标没有可用的镜像对应，请先关闭图层镜像")
    return index


def _publish(output, data, model, changed_layers):
    output = Path(output).absolute()
    if output.suffix.lower() != ".json":
        raise ValueError("output 应为新的 .json 方案路径")
    if output.exists() or output.is_symlink():
        raise FileExistsError(f"目标方案已存在：{output}")
    raw = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False).encode("utf-8")
    with tempfile.NamedTemporaryFile(dir=output.parent, delete=False) as temp:
        staged = Path(temp.name)
    try:
        staged.write_bytes(raw)
        checked = read_project(staged)
        for layer in checked["layers"]:
            if not (ROOT / layer["asset"]).is_file():
                raise ValueError(f"找不到素材：{layer['asset']}")
        for index in sorted(changed_layers):
            paint = {part: Image.new("RGBA", model.vehicle.size(part)) for part in model.vehicle.parts}
            model.project(checked["layers"][index], paint)
            if not any(image.getbbox() for image in paint.values()):
                raise ValueError(f"图层 {index} 没有在目标 UV 上产生可见像素，请调整范围、视角、位置或素材")
        if os.name == "nt":
            os.rename(staged, output)  # Windows rename fails if another writer wins.
        else:
            os.link(staged, output)
    finally:
        staged.unlink(missing_ok=True)
    return {"project": str(output), "revision": hashlib.sha256(raw).hexdigest()}


def new_project(vehicle, output):
    """Create an empty editor project from a prepared vehicle config or a studio vehicle ID."""
    model = Model(Vehicle(vehicle))
    data = {"format": "vehicle-studio-2", "canvas": list(CANVAS), "vehicle": model.vehicle.config, "layers": []}
    return _publish(output, data, model, ())


def apply_edits(project, output, operations, expected_revision=None):
    """Publish one new, reopenable JSON. Errors leave both original and destination untouched."""
    if not isinstance(operations, list) or not operations:
        raise ValueError("operations 需要至少一项操作")
    data, model, revision = _snapshot(project)
    if expected_revision is not None and revision != expected_revision:
        raise ValueError("源方案已变化，请重新读取 revision")
    # read_project has migrated legacy tile defaults; persist those semantics in the current format.
    data["format"] = "vehicle-studio-2"
    changed_layers = set()
    for number, op in enumerate(operations):
        try:
            index = _apply(op, data, model)
            if index is not None:
                changed_layers.add(index)
        except (ValueError, TypeError, KeyError, OverflowError) as error:
            raise ValueError(f"operations[{number}]：{error}") from error
    result = _publish(output, data, model, changed_layers)
    return dict(result, source_project=str(Path(project).resolve()), applied=len(operations))
