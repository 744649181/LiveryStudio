"""A visible square split between UV islands, with an occluded third triangle."""
import gc
import weakref
from unittest.mock import patch

import numpy as np
from PIL import Image

import projection


class FakeVehicle:
    parts = ["body"]
    midline = 0

    def size(self, part):
        return (80, 40)


def check():
    with patch.object(projection, "CANVAS", (96, 96)):
        model = projection.Model.__new__(projection.Model)
        model.vehicle = FakeVehicle()
        model.xyz = np.array([[[-1, 1, 1], [1, 1, 1], [-1, -1, 1]],
                              [[1, 1, 1], [1, -1, 1], [-1, -1, 1]],
                              [[-1, 1, 0], [1, 1, 0], [-1, -1, 0]]], dtype=float)
        model.normal = np.array([[0, 0, 1]] * 3)
        model.part = np.zeros(3, dtype=int)
        model.uv = np.array([[[0, 0], [.3, 0], [0, 1]], [[.65, 0], [.65, 1], [.35, 1]],
                             [[.7, 0], [1, 0], [.7, 1]]])
        art = np.zeros((96, 96, 4), np.uint8)
        art[:, :48] = [224, 33, 18, 255]
        art[:, 48:] = [19, 80, 226, 255]
        layer = dict(view="右侧", asset="asymmetric.png", width=96, angle=0, x=48, y=48)
        maps = {"body": Image.new("RGBA", (80, 40))}
        with patch.object(projection, "source", return_value=Image.fromarray(art)):
            model.project(layer, maps)
        rgba = np.asarray(maps["body"])
        assert rgba[:, :24, 3].any() and rgba[:, 28:52, 3].any()
        assert not rgba[:, 56:, 3].any(), "paint projected through the visible surface"
        proof = np.asarray(model.proof("右侧", maps))
        for xpos, ypos in ((40, 40), (54, 41), (42, 54), (55, 55)):
            np.testing.assert_array_equal(proof[ypos, xpos], art[ypos, xpos, :3])
        blank = np.asarray(model.view("右侧")[2])
        assert np.array_equal(proof[5, 5], blank[5, 5])
        model.group = np.zeros(3, dtype=int)
        model.meshes = ["panel"]
        panel = model.blocks.at(0, "面板")
        island = model.blocks.at(0, "UV岛")
        assert model.blocks.at(1, "面板") == panel and model.blocks.at(1, "UV岛") != island
        assert model.blocks.at(2, "面板") != panel and model.opposite(panel) is None
        with patch.object(projection, "source", return_value=Image.fromarray(art)):
            for scope in (panel, island):
                isolated = {"body": Image.new("RGBA", (80, 40))}
                model.project(dict(layer, scope=scope), isolated)
                paint = np.asarray(isolated["body"])[:, :, 3] > 0
                _, mask = model.block_mask(scope)
                assert paint.any() and not paint[~np.asarray(mask, dtype=bool)].any()
                assert paint[:, 28:52].any() == (scope == panel)
        model.uv[2] = model.uv[0]
        del model.blocks
        assert model.blocks.at(2, "UV岛") != model.blocks.at(0, "UV岛")
        first_mask = model.block_mask(model.blocks.at(0, "UV岛"))[1]
        shared_mask = model.block_mask(model.blocks.at(2, "UV岛"))[1]
        assert first_mask.tobytes() == shared_mask.tobytes()
        island0 = model.blocks.at(0, "UV岛")
        island1 = model.blocks.at(1, "UV岛")
        island2 = model.blocks.at(2, "UV岛")
        combined = projection.block_union([island0, panel, island1, panel])
        assert len(combined) == 3 and model.scoped_faces(combined).tolist() == [0, 1]
        assert model.scope_contains(combined, 0) and not model.scope_contains(combined, 2)
        permitted, shared = model.region_atlases(combined)["body"]
        assert shared > 0 and not np.asarray(permitted)[:, :24].any() and np.asarray(permitted)[:, 28:52].any()
        with patch.object(projection, "source", return_value=Image.fromarray(art)):
            isolated = {"body": Image.new("RGBA", (80, 40))}
            model.project(dict(layer, scope=combined), isolated)
            paint = np.asarray(isolated["body"])[:, :, 3] > 0
            assert paint.any() and not paint[~np.asarray(permitted, dtype=bool)].any()
        joined = projection.block_union([island0, island2])
        assert model.region_atlases(joined)["body"][1] == 0
        assert np.asarray(model.block_masks(joined)["body"])[:, :24].any()
        pattern = art[:4, 46:50]
        tile = dict(asset="tile", tile=True, angle=0, width=4, x=0, y=0, opacity=.5)
        with patch.object(projection, "source", return_value=Image.fromarray(pattern)):
            original = np.asarray(projection.placement(tile)[0])
            shifted = np.asarray(projection.placement(dict(tile, x=1))[0])
            rotated = np.asarray(projection.placement(dict(tile, angle=90))[0])
            assert np.array_equal(shifted[:, 1:], original[:, :-1])
            np.testing.assert_array_equal(rotated[:4, :4, :3], np.rot90(pattern)[:, :, :3])
            assert np.all(rotated[:, :, 3] == 127)
        model.vehicle.parts = ["body", "track"]
        model.vehicle.tiled_cutout_slot = 1
        model.vehicle.cutout_alpha = np.array([[255], [0], [255], [0]], dtype="u1")
        model.part = np.array([1, 1, 0])
        model.uv[:] = np.array([[[0, 0], [1, 0], [0, 2]], [[1, 0], [1, 2], [0, 2]],
                                [[0, 0], [1, 0], [0, 1]]])
        track = Image.new("RGBA", (1, 4))
        track.putdata([(240, 180, 30, 255), (40, 50, 40, 0), (175, 114, 25, 255), (40, 50, 40, 0)])
        colors = {"body": Image.new("RGBA", (1, 1), (24, 70, 55, 255)), "track": track}
        camera = (0, 0, 0, 0, 0, 32)
        proof = np.asarray(model.proof(camera, colors))
        for row, expected in [(18, (240, 180, 30)), (25, (24, 70, 55)), (34, (175, 114, 25)),
                              (50, (240, 180, 30)), (57, (24, 70, 55))]:
            np.testing.assert_array_equal(proof[row, 20], expected)
    previous_vehicle = weakref.ref(model)
    del model
    gc.collect()
    assert previous_vehicle() is None, "Projection and surface caches kept the discarded vehicle alive"
    print("PASS: panel across a seam, UV islands, occlusion, atlas round trip and tiled track cutouts")


if __name__ == "__main__":
    check()
