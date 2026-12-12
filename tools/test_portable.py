"""Smoke-test the released ZIP from an unrelated working directory on Windows."""
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import zipfile

from PIL import Image, ImageChops


def check(archive):
    with tempfile.TemporaryDirectory(prefix="涂装 验收-") as temp:
        outside = Path(temp)
        with zipfile.ZipFile(archive) as package:
            package.extractall(outside)
        studio = outside / "战争雷霆涂装工作室"
        exe = studio / "战争雷霆涂装工作室.exe"
        env = {key: value for key, value in os.environ.items()
               if not key.startswith(("PYTHON", "CONDA", "WT_")) and key not in {"TCL_LIBRARY", "TK_LIBRARY"}}
        env["PATH"] = str(Path(os.environ["SystemRoot"]) / "System32")
        model = outside / "白模.glb"
        output = outside / "试烘焙"
        plan = studio / "preview/projection/炮塔转角示例.json"
        subprocess.run([exe, "--white-glb", model, "--bake", plan, "--out", output],
                       cwd=outside, env=env, check=True, timeout=240)
        with model.open("rb") as glb:
            assert struct.unpack("<4sII", glb.read(12)) == (b"glTF", 2, model.stat().st_size)
        skin = output / "PLZ05_projection"
        template = studio / "template_cn_plz_05"
        assert (skin / "cn_plz_05.blk").read_bytes() == (template / "cn_plz_05.blk").read_bytes()
        assert len(list(skin.glob("*.tga"))) == 6
        painted = []
        for original in template.glob("*.tga"):
            with Image.open(original) as before, Image.open(skin / original.name) as after:
                assert after.format == "TGA" and before.size == after.size
                if ImageChops.difference(before.convert("RGB"), after.convert("RGB")).getbbox():
                    painted.append(original.name)
        assert painted, "Example decal did not change any game texture"
        assert (output / "方案.json").is_file()
    print("OK - relocated EXE exported a GLB, an editable plan and six game textures")


if __name__ == "__main__":
    check(Path(sys.argv[1]).resolve())
