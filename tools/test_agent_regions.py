"""Check cross-seam adjacency, overlapping texture pixels and unambiguous geometric mirror scopes."""
from types import SimpleNamespace

import numpy as np

from agent_regions import describe_region, list_regions, selection_advice, smart_select_face, suggest_regions
from projection import Model


def check():
    model = Model.__new__(Model)
    model.vehicle = SimpleNamespace(parts=["surface"], midline=0, size=lambda part: (32, 16))
    a, b, c, d, e = (0, 0, 1), (1, 0, 1), (0, 1, 1), (1, 1, 1), (1, 0, 2)
    model.xyz = np.array([[a, b, c], [b, d, c], [b, e, d], [(3, 0, 1), (4, 0, 1), (3, 1, 1)],
                          [(3, 0, -1), (3, 1, -1), (4, 0, -1)]], dtype=float)
    uv1 = [(0, 0), (.25, 0), (0, .5)]
    model.uv = np.array([uv1, [(.5, .5), (.75, .5), (.5, 1)], [(.1, .8), (.2, .8), (.2, .9)],
                         uv1, [(.7, 0), (1, 0), (.7, .3)]])
    vectors = np.cross(model.xyz[:, 1] - model.xyz[:, 0], model.xyz[:, 2] - model.xyz[:, 0])
    model.normal = vectors / np.linalg.norm(vectors, axis=1)[:, None]
    model.meshes = ["body", "plate_r", "plate_l"]
    model.group = np.array([0, 0, 0, 1, 2])
    model.part = np.zeros(5, dtype=int)
    panel = model.blocks.at(0, "面板")
    detail = describe_region(model, panel)
    assert detail["faces"] == 2 and len(detail["uv_islands"]) == 2
    assert detail["adjacent_panels"] == [dict(scope=model.blocks.at(2, "面板"), shared_edges=1)]
    coverage = detail["uv_coverage"]["surface"]
    assert 0 < coverage["shared_with_outside_texels"] < coverage["covered_texels"]
    assert detail["mirror"]["status"] == "no_unique_match"
    right, left = (model.blocks.at(i, "面板") for i in (3, 4))
    assert describe_region(model, right)["mirror"]["opposite"] == left
    assert describe_region(model, [right])["mirror"]["outside_group"] == [dict(source=right, opposite=left)]
    assert describe_region(model, [right, left])["mirror"]["status"] == "unique"
    assert list_regions(model, kind="材质")["items"] == [dict(scope="材质/surface", faces=5)]
    assert list_regions(model, kind="UV岛", mesh="body", limit=1)["total"] == 3
    selected = suggest_regions(model, direction="右侧面", mesh="body")["items"]
    assert len(selected) == 1 and selected[0]["scope"] == panel and selected[0]["area_model_units2"] == 1
    neighbor = model.blocks.at(2, "面板")
    choices = selection_advice(model, panel, {})["suggestions"]
    assert [choice["members"] for choice in choices] == [[panel], [panel, neighbor]]
    assert selection_advice(model, right, {})["suggestions"][-1]["members"] == [right, left]
    taken = selection_advice(model, panel, {"折面": [neighbor]})["suggestions"]
    assert [row["members"] for row in taken] == [[panel]]
    existing = selection_advice(model, panel, {"主面": [panel]})["suggestions"]
    assert len(existing) == 1 and existing[0]["name"] == "主面"
    smart_body = smart_select_face(model, 0, {"主面": [panel]})
    assert smart_body["paintable"] is True
    kinds = [p["kind"] for p in smart_body["plans"]]
    assert "existing_group" in kinds and "adjacent_expand" in kinds and "uv_island" in kinds and "single_panel" in kinds
    smart_mirror = smart_select_face(model, 3, {})
    assert smart_mirror["plans"][0]["kind"] == "mirror_pair"
    assert set(smart_mirror["plans"][0]["members"]) == {right, left}
    print("OK - region scopes, physical edges, shared UVs, restricted mirror pairs, smart select and ranked suggestions")


if __name__ == "__main__":
    check()
