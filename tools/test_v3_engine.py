"""End-to-end tests for vehicle-studio-3 bundles, parametric art, GPU 4K/PBR baker, hot-reload, and placement scorer."""
from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))

import delivery_v3
import gpu_baker
import ops_v3
import parametric_art
import placement_score
import project_v3
from projection import ROOT, Model, Vehicle


def run_tests() -> None:
    # 1. Legacy v2 migration & offline missing-asset placeholder + relink
    legacy_path = ROOT / "preview/projection/元素排布示例.json"
    proj, bundle_none, rev0 = project_v3.load_project_v3(legacy_path)
    assert proj["format"] == project_v3.FORMAT_V3
    assert bundle_none is None and len(proj["nodes"]) == 4

    with tempfile.TemporaryDirectory() as tmp_str:
        tmp = Path(tmp_str)

        # Save self-contained .livery bundle and export portable .livery.zip
        saved_bundle, rev1 = project_v3.save_project_v3(proj, tmp / "demo_skin")
        assert saved_bundle.name == "demo_skin.livery"
        assert (saved_bundle / "project.json").is_file()
        assert any((saved_bundle / "assets").glob("*.png"))

        portable_zip = project_v3.export_portable_bundle_zip(saved_bundle, tmp / "demo_portable.livery.zip")
        unpacked_proj, unpacked_dir, _ = project_v3.load_project_v3(portable_zip)
        assert unpacked_dir is not None and len(unpacked_proj["nodes"]) == 4

        # Simulate missing external asset & verify placeholder + relink
        broken = project_v3.create_empty_v3("plz05", "脱机测试")
        missing_aid = project_v3.register_asset_file(broken, "nonexistent/ghost_badge.png")
        assert broken["assets"][missing_aid]["missing"] is True
        placeholder = project_v3.resolve_asset_image(broken, missing_aid)
        assert placeholder.size == (512, 512) and placeholder.mode == "RGBA"
        real_badge = next((ROOT / "assets/elements").glob("*.png"))
        project_v3.relink_asset(broken, missing_aid, real_badge, bundle_dir=saved_bundle)
        assert broken["assets"][missing_aid]["missing"] is False

        # 2. Parametric Text/Plate & Geometric Stripe/Hazard rasterization
        txt_img = parametric_art.render_text_layer({
            "text": "武-A078",
            "font": "msyh",
            "size": 96,
            "fill": "#14181A",
            "stroke": "#FFFFFF",
            "stroke_width": 3,
            "plate": True,
            "plate_fill": "#F4F8F5",
            "plate_gradient": "#46C96B",
            "plate_border": "#14181A",
            "plate_radius": 12,
        })
        assert txt_img.mode == "RGBA" and txt_img.width > 120 and txt_img.height > 60

        vert_img = parametric_art.render_text_layer({
            "text": "向光启动",
            "vertical": True,
            "size": 80,
            "fill": "#F0DFA8",
        })
        assert vert_img.height > vert_img.width

        hazard_img = parametric_art.render_shape_layer({
            "shape": "hazard",
            "canvas_size": [600, 100],
            "fill": "#F2B830",
            "fill_end": "#181C1E",
            "stripe_pitch": 48,
            "stripe_angle": 45,
        })
        assert hazard_img.size == (600, 100)

        elements = parametric_art.list_builtin_elements()
        assert len(elements) >= 10

        # 3. Unified ops_v3: folders, solo, scope clipping, fill_recolor, text, shape, material PBR, 4K GPU bake
        # Prepare a temporary vehicle copy with a synthetic _n normal map to verify R/B PBR synthesis & G/A preservation!
        veh_dir = tmp / "veh_pbr"
        shutil.copytree(ROOT / "template_cn_plz_05", veh_dir)
        # Create a synthetic plz_05_turret_n.tga with distinct G=137, A=211 normal channels
        turret_size = (2048, 2048)
        n_orig = np.zeros((turret_size[1], turret_size[0], 4), dtype=np.uint8)
        n_orig[:, :] = [80, 137, 10, 211]  # R=80, G=137 (Normal Y), B=10, A=211 (Normal X)
        Image.fromarray(n_orig, "RGBA").save(veh_dir / "plz_05_turret_n.tga")

        pbr_veh_cfg = {
            "name": "PLZ-05 PBR Test",
            "model": str(Vehicle("plz05").model),
            "template": str(veh_dir),
            "blk": str(veh_dir / "cn_plz_05.blk"),
        }
        model = Model(Vehicle(pbr_veh_cfg))
        top_panels = placement_score.recommend_clean_placements(model, direction="右侧面", material="plz_05_turret", top_k=2)
        assert len(top_panels["recommendations"]) >= 1
        turret_panel = top_panels["recommendations"][0]["scope"]
        assert top_panels["recommendations"][0]["overall_score"] > 40.0

        v3_proj = project_v3.create_empty_v3(pbr_veh_cfg, "第78旅测试")
        ops = [
            {"op": "create_group", "name": "右炮塔净面", "members": [turret_panel]},
            {"op": "add_folder", "id": "fld_turret", "name": "右炮塔图层组", "group": "右炮塔净面"},
            {
                "op": "add_fill_recolor",
                "id": "rec_base",
                "parent_id": "fld_turret",
                "color_spec": {"mode": "solid", "target_color": "#3B7A6E", "strength": 1.0, "preserve_shading": True},
                "material": {"mode": "metal", "smoothness": 0.85, "metalness": 0.90},
            },
            {
                "op": "add_shape",
                "id": "shp_stripe",
                "parent_id": "fld_turret",
                "view": "右侧",
                "width": 360,
                "angle": -22,
                "blend_mode": "overlay",
                "feather": [0.0, 0.1, 0.0, 0.1],
                "shape_spec": {"shape": "stripe", "canvas_size": [600, 90], "fill": "#F2B830", "fill_end": "#FF7043"},
            },
            {
                "op": "add_text",
                "id": "txt_unit",
                "parent_id": "fld_turret",
                "view": "右侧",
                "width": 240,
                "detail_preserve": 0.65,
                "text_spec": {"text": "第78旅", "size": 120, "fill": "#F4F4F2", "stroke": "#14181A", "stroke_width": 6},
            },
            {"op": "add_bookmark", "name": "右舷主审位", "camera": list(model.fitted("右侧", (turret_panel,)))},
        ]
        v3_proj, touched = ops_v3.apply_v3_operations(v3_proj, ops, model)
        assert len(touched) == 4

        # Eyedropper stats check
        sample_info = gpu_baker.sample_template_color(model, "plz_05_turret", 0.5, 0.5)
        eye_stats = gpu_baker.preview_eyedropper_stats(
            model, ["组合/右炮塔净面"], v3_proj["groups"], sample_info["hex"], tolerance=12.0
        )
        assert eye_stats["writable_texels"] > 0 and eye_stats["matched_texels"] <= eye_stats["writable_texels"]

        # Test Solo semantics
        solo_proj, _ = ops_v3.apply_v3_operations(
            v3_proj, [{"op": "update_node", "id": "txt_unit", "changes": {"solo": True}}], model
        )
        flat_solo = project_v3.flatten_render_stack(solo_proj)
        assert [n["id"] for n in flat_solo] == ["txt_unit"]

        # Test GPU 4K Bake + PBR _n G/A preservation + Hot-reload In-Place Overwrite!
        v3_proj["bake_resolution"] = "4k"
        fake_game = tmp / "WarThunder"
        (fake_game / "content").mkdir(parents=True)
        (fake_game / "aces.vromfs.bin").write_bytes(b"wt")

        baker = gpu_baker.GPUBaker(model)
        install_1 = delivery_v3.install_skin_hot_reload(model, v3_proj, fake_game, baker=baker)
        assert install_1["overwritten"] is False
        installed_dir = Path(install_1["installed_dir"])
        assert (installed_dir / "plz_05_turret_n.tga").is_file()
        assert "plz_05_turret_n.tga" in (installed_dir / "cn_plz_05.blk").read_text(encoding="utf-8")

        with Image.open(installed_dir / "plz_05_turret.tga") as baked_turret:
            assert baked_turret.size == (4096, 4096)

        with Image.open(installed_dir / "plz_05_turret_n.tga") as baked_n:
            assert baked_n.size == (4096, 4096)
            n_arr = np.asarray(baked_n)
            # G (Normal Y = 137) and A (Normal X = 211) MUST be 100% preserved everywhere!
            assert np.all(n_arr[:, :, 1] == 137), f"Normal Y (G) channel was corrupted: unique={np.unique(n_arr[:, :, 1])[:10]}"
            assert np.all(n_arr[:, :, 3] == 211), f"Normal X (A) channel was corrupted: unique={np.unique(n_arr[:, :, 3])[:10]}"
            # R (smoothness) and B (metalness) MUST have increased in painted region!
            assert n_arr[:, :, 0].max() > 180 and n_arr[:, :, 2].max() > 180

        # Second install must overwrite the EXACT SAME directory (in-place hot reload, no extra UUID folders!)
        install_2 = delivery_v3.install_skin_hot_reload(model, v3_proj, fake_game, baker=baker)
        assert install_2["overwritten"] is True
        assert install_2["installed_dir"] == install_1["installed_dir"]
        assert len(list((fake_game / "UserSkins").iterdir())) == 1

        # Export full package + WT Live ZIP
        exp_res = delivery_v3.export_skin_package(
            model, v3_proj, tmp / "release_out", include_proofs=True, include_showcase=False, baker=baker
        )
        assert Path(exp_res["zip_path"]).is_file()
        assert any("书签_右舷主审位" in p for p in exp_res["previews"])

    print("PASS: v3 bundle, relink, parametric text/shape, solo/folder scope, 4K GPU bake, _n PBR G/A preservation, hot-reload & clean-surface scorer")


if __name__ == "__main__":
    run_tests()
