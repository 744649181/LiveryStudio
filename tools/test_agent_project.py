"""Exercise the same file/API path used by an agent on a minimal non-PLZ vehicle."""
import json
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image

from agent_project import apply_edits, inspect_project, new_project
from projection import Model, Vehicle, read_project


def check():
    with tempfile.TemporaryDirectory(prefix="涂装 协作 ") as folder:
        root = Path(folder)
        Image.new("RGBA", (32, 32), "white").save(root / "demo.tga")
        Image.new("RGBA", (16, 16), "blue").save(root / "decal.png")
        Image.new("RGBA", (16, 16)).save(root / "empty.png")
        (root / "demo.blk").write_text('replace_tex { from:t="demo*" to:t="demo.tga" }')
        (root / "demo.mtl").write_text("newmtl demo\nmap_Kd demo.tga\n")
        (root / "demo.obj").write_text("mtllib demo.mtl\no sample\nusemtl demo\n"
                "v -1 0 1\nv 1 0 1\nv 0 1 1\nvt 0 0\nvt 0.45 0\nvt 0.25 1\nf 1/1 2/2 3/3\n"
                "o remote\nv 5 0 1\nv 7 0 1\nv 6 1 1\nvt 0.55 0\nvt 1 0\nvt 0.75 1\nf 4/4 5/5 6/6\n")
        vehicle = {"name": "Paint sample", "model": str(root / "demo.obj"),
                   "template": str(root), "blk": str(root / "demo.blk")}
        model = Model(Vehicle(vehicle))
        panel, island = model.blocks.at(0, "面板"), model.blocks.at(0, "UV岛")
        project = root / "原稿.json"
        config = root / "vehicle.json"
        config.write_text(json.dumps(vehicle), encoding="utf-8")
        created = new_project(config, project)
        assert created["revision"] == inspect_project(project)["revision"]
        data = read_project(project)
        data["author_metadata"] = {"keep": 9}
        project.write_text(json.dumps(data), encoding="utf-8")
        original = project.read_bytes()
        start = inspect_project(project)
        assert start["vehicle"]["name"] == "Paint sample" and start["layers"] == []
        group = {"op": "create_group", "name": "侧面", "members": [panel]}
        add = {"op": "add_decal", "asset": str(root / "decal.png"), "scope": panel,
               "view": "右侧", "width": 400}
        batch = [group, add, {"op": "assign_scope", "index": 0, "group": "侧面"},
                 {"op": "set_layer", "index": 0, "changes": {"angle": 5}}]
        output = root / "编辑副本.json"
        with ThreadPoolExecutor(2) as pool:
            workers = [pool.submit(apply_edits, project, output, batch, start["revision"]) for _ in range(2)]
        errors = [job.exception() for job in workers if job.exception()]
        assert len(errors) == 1 and isinstance(errors[0], FileExistsError), errors
        result = next(job.result() for job in workers if not job.exception())
        current = inspect_project(output)
        assert result["revision"] == current["revision"] and result["applied"] == 4
        layer = current["layers"][0]
        assert layer["scope"] == (panel,) and layer["angle"] == 5 and layer["index"] == 0
        assert current["groups"]["侧面"] == (panel,)
        assert read_project(output)["author_metadata"] == {"keep": 9} and project.read_bytes() == original
        edited_source = output.read_bytes()
        remote = {"op": "assign_scope", "index": 0, "scope": model.blocks.at(1, "面板")}
        rejected = root / "不应生成.json"
        failures = [
            (project, [add], "stale", "revision"),
            (project, [dict(add, scope="面板/另一载具")], None, "分块"),
            (project, [dict(add, x=0)], None, "同时"),
            (project, [dict(add, x=-800, y=-800)], None, "可见像素"),
            (project, [dict(add, asset=str(root / "empty.png"))], None, "可见像素"),
            (project, [group, dict(group, name="重叠", members=[island])], None, "占用"),
            (output, [{"op": "set_layer", "index": True, "changes": {"angle": 0}}], None, "index"),
            (output, [{"op": "set_layer", "index": 0, "changes": {"width": 0}}], None, "大小"),
            (output, [{"op": "assign_scope", "index": 0, "group": "missing"}], None, "分区"),
            (output, [remote], None, "可见像素"),
            (output, [{"op": "set_layer", "index": 0, "changes": {"x": -5000}}], None, "可见像素"),
        ]
        for path, changes, revision, message in failures:
            try:
                apply_edits(path, rejected, changes, revision)
            except ValueError as error:
                assert message in str(error), error
            else:
                raise AssertionError(changes)
            assert not rejected.exists()
        aligned = root / "重新对准.json"
        apply_edits(output, aligned, [dict(remote, view="右侧")])
        moved = read_project(aligned)["layers"][0]
        assert moved["scope"] == remote["scope"] and moved["camera"] != layer["camera"] and moved["angle"] == 5
        assert output.read_bytes() == edited_source and project.read_bytes() == original
        untouched = read_project(output)
        untouched["layers"].append(dict(untouched["layers"][0], x=-5000))
        aligned.write_text(json.dumps(untouched), encoding="utf-8")
        second = root / "保留历史图层.json"
        apply_edits(aligned, second, [dict(remote, view="右侧")])
        assert read_project(second)["layers"][1] == untouched["layers"][1]
        legacy = dict(data, format="plz05-projection-1",
                      layers=[{"asset": str(root / "decal.png"), "tile": True, "view": "右侧"}])
        project.write_text(json.dumps(legacy), encoding="utf-8")
        apply_edits(project, rejected, [{"op": "set_layer", "index": 0, "changes": {"width": 23}}])
        assert read_project(rejected)["layers"][0]["width"] == 23
    print("PASS: non-PLZ paint, UV hit, groups, revision, no-overwrite concurrent edits, legacy migration")


if __name__ == "__main__":
    check()
