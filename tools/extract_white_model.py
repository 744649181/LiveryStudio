"""Find War Thunder exterior models in an installed game and extract a white GLB."""
import argparse
import contextlib
import hashlib
import json
import os
import re
import shutil
import string
import subprocess
import sys
import tempfile
from pathlib import Path


FROZEN = getattr(sys, "frozen", False)
ROOT = Path(sys.executable).resolve().parent if FROZEN else Path(__file__).resolve().parents[1]
EXPLORER = (Path(sys._MEIPASS) if FROZEN else
            Path(os.getenv("WT_ASSET_EXPLORER") or ROOT / ".tmp_wt/wt-asset-explorer").resolve())


def backend_command():
    if FROZEN:
        return [str(ROOT / "WTExtract.exe")]
    for folder in (EXPLORER / ".venv", ROOT / ".tmp_wt/venv"):
        python = folder / "Scripts/python.exe"
        if python.is_file():
            break
    else:
        python = Path(sys.executable)
    return [str(python), "-X", "utf8", str(Path(__file__).resolve())]


def is_game(path):
    return (path / "aces.vromfs.bin").is_file() and (path / "content").is_dir()


def detect_game():
    from studio_preferences import get_game_path
    return get_game_path()


def find_game():
    if os.getenv("WT_GAME_DIR"):
        game = Path(os.environ["WT_GAME_DIR"]).expanduser()
        if is_game(game):
            return game
    if os.name == "nt":
        drives = (os.listdrives() if hasattr(os, "listdrives") else
                  [f"{letter}:/" for letter in string.ascii_uppercase[2:]])
        locations = ("Steam/steamapps/common/War Thunder", "SteamLibrary/steamapps/common/War Thunder",
                     "Program Files (x86)/Steam/steamapps/common/War Thunder", "Games/WarThunder",
                     "WarThunder", "Games/War Thunder")
        for drive in drives:
            for location in locations:
                candidate = Path(drive) / location
                if is_game(candidate):
                    return candidate
    return None


def normalized(name):
    return re.sub(r"[\s_-]+", "", name.casefold())


def matching_rows(rows, query, exact=False):
    key = normalized(query)
    if exact:
        # Prefer a literal ID/model: j11 and j_11 are different aircraft.
        for field in ("id", "model"):
            hits = [row for row in rows if query.casefold() == row[field].casefold()]
            if hits:
                return hits
    fields = ("id", "model", "name")
    if exact:
        return [row for row in rows if any(key == normalized(row[f]) for f in fields)]
    return [row for row in rows if any(key in normalized(row[f]) for f in fields)]


def extract(library, ref, destination):
    from skin_studio import white_glb_from_obj
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".wt-white-", dir=destination.parent) as tmp:
        stage = Path(tmp)
        obj = library.export_obj(ref, stage, lambda _: None, textures=False, lod=0)
        result = stage / "white.glb"
        white_glb_from_obj(obj, result)
        # Publish the finished file without clobbering a concurrent export.
        if os.name == "nt":
            result.rename(destination)
        else:
            os.link(result, destination)


def status(message):
    print(message, file=sys.stderr, flush=True)


def prepare_vehicle(game, library, row, ref):
    from projection import Model, Vehicle
    from wt_vehicle_template import prepare_template

    vehicle_id = row["id"]
    if not re.fullmatch(r"[a-zA-Z0-9_.-]+", vehicle_id) or vehicle_id in (".", ".."):
        raise ValueError(f"无效载具 ID：{vehicle_id}")
    version = [str(game), ref.name, ref.grp, "studio-vehicle-v1"]
    for path in (game / ref.grp, game / "aces.vromfs.bin", game / "warthunder.yup"):
        if path.is_file():
            stat = path.stat()
            version.extend([stat.st_size, stat.st_mtime_ns])
    digest = hashlib.sha256(json.dumps(version).encode()).hexdigest()[:16]
    cache = library.cache_dir / "vehicles"
    destination = cache / f"{vehicle_id}-{digest}"
    config = destination / "vehicle.json"
    if config.is_file():
        if row.get("name_en"):
            try:
                existing_cfg = json.loads(config.read_text(encoding="utf-8"))
                if not existing_cfg.get("name_en"):
                    existing_cfg["name_en"] = row["name_en"]
                    config.write_text(json.dumps(existing_cfg, ensure_ascii=False, indent=2), encoding="utf-8")
            except Exception:
                pass
        Vehicle(config)
        return config
    cache.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".prepare-", dir=cache) as tmp:
        bundle = Path(tmp) / "vehicle"
        status(f"正在提取 {row['name']} 的外观和 UV…")
        model = bundle / "white.glb"
        extract(library, ref, model)
        status("正在准备涂装模板和原尺寸贴图…")
        blk = prepare_template(game, vehicle_id, ref.name, library, ref, bundle, status)
        category = {"地面载具": "tanks", "舰艇": "ships", "直升机": "helicopters",
                    "固定翼飞机": "aircrafts"}.get(row["type"], Path(ref.grp).parent.name)
        vehicle = Vehicle(dict(name=row["name"], category=category, model=str(model),
                               template=str(blk.parent), blk=str(blk)))
        if not blk.is_relative_to(bundle):
            folder = bundle / "template"
            folder.mkdir(exist_ok=True)
            for file in [blk.name, *vehicle.files]:
                shutil.copy2(blk.parent / file, folder / file)
            blk = folder / blk.name
        data = dict(name=row["name"], name_en=row.get("name_en") or row["name"], category=category, model=model.name,
                    template=str(blk.parent.relative_to(bundle)), blk=str(blk.relative_to(bundle)))
        staged_config = bundle / config.name
        staged_config.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        status("正在核对模型上的可涂部件…")
        Model(Vehicle(staged_config))
        try:
            bundle.rename(destination)
        except OSError:
            if not config.is_file():
                raise
            Vehicle(config)
    return config


def run(args):
    game = args.game_dir or detect_game()
    if game is None or not is_game(game):
        raise ValueError("找不到游戏资源，请用 --game-dir 指定含 aces.vromfs.bin 和 content 的 War Thunder 目录。")
    game = game.resolve()
    if args.out and (args.out.exists() or args.out.suffix.lower() != ".glb"):
        raise ValueError(f"请选择新的 .glb 输出文件：{args.out}")
    if not FROZEN:
        if not (EXPLORER / "wtx/assets.py").is_file():
            raise ValueError("找不到 WT Asset Explorer 源码目录，请按 docs/other_vehicle.md 安装或设置 WT_ASSET_EXPLORER。")
        sys.path.insert(0, str(EXPLORER))
    os.environ["WTX_ROOT"] = str(EXPLORER)
    # The decoder prints diagnostics on stdout. Keep the list machine-readable.
    with open(os.devnull, "w") as quiet, contextlib.redirect_stdout(quiet):
        from wtx.assets import AssetLibrary, AssetRef, DYNMODEL_ID
        from util import log
        from wt_vehicle_catalog import catalog_rows
        library = AssetLibrary(game, ROOT / "work/white_model_cache")
        status("正在扫描游戏资源…")
        library.build_index(lambda _: None)
        log.setMuted(True)
        rows = catalog_rows(game, library, status)
        if args.catalog:
            public = [
                {
                    "id": row["id"],
                    "name": row["name"],
                    "name_en": row.get("name_en") or row["name"],
                    "type": row["type"],
                    "model": row["model"],
                }
                for row in rows
            ]
            return [json.dumps(public, ensure_ascii=False)]
        if args.list is not None:
            return sorted({row["model"] for row in matching_rows(rows, args.list)})
        if args.prepare is not None:
            hits = [row for row in rows if row["id"].casefold() == args.prepare.casefold()]
            if len(hits) != 1:
                raise ValueError(f"找不到可用的载具 ID：{args.prepare}")
        else:
            hits = matching_rows(rows, args.model, exact=True)
            if len({(row["model"], row["grp"]) for row in hits}) != 1:
                suggestions = hits or matching_rows(rows, args.model)
                ids = "、".join(row["id"] for row in suggestions[:12])
                raise ValueError(f"无法唯一确定模型「{args.model}」，请指定完整载具 ID。{ids}")
        row = hits[0]
        ref = AssetRef(row["model"], row["grp"], DYNMODEL_ID)
        if row.get("unit_blk"):
            library.vehicle_blk = Path(row["unit_blk"])
        if args.prepare is not None:
            return [str(prepare_vehicle(game, library, row, ref))]
        extract(library, ref, args.out)
        return [str(args.out.resolve())]


def main():
    if FROZEN:
        # The picker reads UTF-8 from the console worker's redirected pipes.
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="搜索本机战争雷霆资源并提取带 UV 的 LOD0 白模")
    actions = parser.add_mutually_exclusive_group(required=True)
    actions.add_argument("--catalog", action="store_true", help="扫描可设计的游戏载具并输出 JSON 目录")
    actions.add_argument("--prepare", metavar="载具ID", help="准备选中载具的模型和涂装模板，输出工作室配置路径")
    actions.add_argument("--list", metavar="关键词", nargs="?", const="", help="按载具 ID、显示名或资源名搜索")
    actions.add_argument("--model", metavar="模型名", help="要提取的准确资源名")
    parser.add_argument("--game-dir", type=Path, help="War Thunder 安装目录，默认自动查找")
    parser.add_argument("--out", type=Path, help="新的白模 .glb 文件")
    args = parser.parse_args()
    if (args.model is not None) != (args.out is not None):
        parser.error("--model 与 --out 必须一起使用")
    if not FROZEN:
        command = backend_command()
        if Path(command[0]) != Path(sys.executable):
            return subprocess.call([*command, *sys.argv[1:]])
    try:
        if os.environ.get("WT_WHITE_MODEL_DIALOG") == "1":
            import _thread
            import threading

            def watch_dialog():
                if os.name == "nt":
                    # Blocking reads here can stall Windows native module imports.
                    import _winapi
                    import msvcrt
                    import time
                    handle = msvcrt.get_osfhandle(0)
                    try:
                        while True:
                            _winapi.PeekNamedPipe(handle, 0)
                            time.sleep(0.1)
                    except BrokenPipeError:
                        pass
                else:
                    os.read(0, 1)
                _thread.interrupt_main()

            threading.Thread(target=watch_dialog, daemon=True).start()
        for line in run(args):
            print(line)
    except KeyboardInterrupt:
        return 130
    except ImportError as error:
        print(f"解包环境缺少依赖：{error}。安装方式见 docs/other_vehicle.md。", file=sys.stderr)
        return 1
    except Exception as error:
        print(f"白模提取失败：{error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
