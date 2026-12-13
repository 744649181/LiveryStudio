"""Import local user skins and install a new skin below War Thunder/UserSkins."""
import copy
import json
import os
import queue
import re
import tempfile
import threading
import uuid
import zipfile
from contextlib import ExitStack
from pathlib import Path, PurePosixPath, PureWindowsPath

from dds_texture import open_texture
from extract_white_model import is_game
from projection import Vehicle, bake_skin
from studio_preferences import tr


def safe_path(name):
    parts = name.replace("\\", "/").split("/")
    if not parts or any(not part or part in (".", "..") or part.endswith((" ", ".")) or
                        re.search(r'[\x00-\x1f:*?"<>|]', part) or PureWindowsPath(part).is_reserved()
                        for part in parts):
        raise ValueError(tr("无效的涂装文件路径", "Invalid skin file path") + f": {name}")
    return PurePosixPath(*parts)


RULE = re.compile(r'\b(set_tex|replace_tex)\s*\{([^{}]*)\}')
FIELD = re.compile(r'\b(from|param|to)\s*:\s*t\s*=\s*"([^"\r\n]*)"\s*;?')


def texture_rules(text):
    text = re.sub(r"//[^\n]*", "", text)
    outside = re.sub(r'\bname\s*:\s*t\s*=\s*"[^"\r\n]*"\s*;?', "", RULE.sub("", text))
    if outside.strip():
        raise ValueError(tr("BLK 包含不支持的指令，请选择使用 set_tex 或 replace_tex 的文本清单。",
                            "Unsupported BLK directive. Select a text BLK with set_tex or replace_tex entries."))
    rules = []
    for kind, body in RULE.findall(text):
        pairs = FIELD.findall(body)
        fields = dict(pairs)
        if (len(fields) != len(pairs) or FIELD.sub("", body).strip() or not fields.get("to") or
                not re.fullmatch(r'[\w.-]+\*?', fields.get("from", "")) or
                not re.fullmatch(r'[\w.-]+', fields.get("param", "camo_skin_tex"))):
            raise ValueError(tr("BLK 贴图映射不完整或格式不支持。", "Unsupported or incomplete BLK texture mapping."))
        safe_path(fields["to"])
        rules.append((kind, fields))
    if not rules:
        raise ValueError(tr("清单没有涂装贴图映射。", "No skin texture mappings found."))
    return rules


def select_manifest(names):
    manifests = [name for name in names if name.suffix.lower() == ".blk"]
    if len(manifests) == 1:
        return manifests[0]
    if manifests:
        raise ValueError(tr("发现多份 BLK，请解压后打开需要的那一份。", "Multiple BLK files. Extract the skin and open the desired BLK file."))
    raise ValueError(tr("所选文件夹或 ZIP 需要包含一份涂装 BLK。", "Select a folder or ZIP containing one skin BLK file."))


def prepare_community_skin(vehicle, source, cache=None):
    source = Path(source).resolve()
    cache = Path(cache) if cache else Path(os.getenv("LOCALAPPDATA") or Path.home()) / "LiveryStudio/community"
    cache.mkdir(parents=True, exist_ok=True)
    with ExitStack() as stack:
        if source.suffix.lower() == ".zip" and source.is_file():
            archive = stack.enter_context(zipfile.ZipFile(source))
            members = archive.infolist()
            if len(members) > 20000:
                raise ValueError(tr("压缩包中的文件过多。", "Skin archive has too many entries."))
            entries = {}
            for info in members:
                if not info.is_dir():
                    path = safe_path(info.filename)
                    key = path.as_posix().casefold()
                    if key in entries:
                        raise ValueError(tr("ZIP 文件名重复", "Duplicate ZIP entry") + f": {path}")
                    entries[key] = info
            manifest = select_manifest(PurePosixPath(n) for n in entries)

            def open_member(path, limit):
                info = entries.get(path.as_posix().casefold())
                if not info or info.file_size > limit:
                    raise ValueError(tr("压缩包成员缺失或过大", "Missing or oversized archive member") + f": {path}")
                return archive.open(info)
        else:
            if source.is_dir():
                manifest_path = select_manifest(source.rglob("*.[bB][lL][kK]")).resolve()
                if not manifest_path.is_relative_to(source):
                    raise ValueError(tr("BLK 位于选择的目录外。", "The skin BLK is outside the selected folder."))
                source = manifest_path
            if not source.is_file() or source.suffix.lower() != ".blk":
                raise ValueError(tr("请选择本地涂装 BLK 或 ZIP。", "Select a local skin BLK or ZIP file."))
            root = source.parent
            manifest = safe_path(source.name)

            def open_member(path, limit):
                target = (root / path).resolve()
                if not target.is_relative_to(root) or not target.is_file() or target.stat().st_size > limit:
                    raise ValueError(tr("贴图缺失、位于目录外或过大", "Missing, external or oversized texture") + f": {path}")
                return target.open("rb")

        with open_member(manifest, 1024 * 1024) as stream:
            rules = texture_rules(stream.read().decode("utf-8-sig"))
        def source_name(fields):
            return fields["from"].rstrip("*").casefold()
        if not any(source_name(fields) in vehicle.texture_slots and
                   (kind == "replace_tex" or fields.get("param") == "camo_skin_tex")
                   for kind, fields in rules):
            raise ValueError(tr("涂装和当前载具没有匹配的颜色贴图，请先打开对应载具。", "This skin has no matching colour texture on the current vehicle."))
        stage = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix=".import-", dir=cache))) / "skin"
        stage.mkdir()
        original = {source_name(fields): fields["to"] for _, fields in
                    texture_rules(vehicle.blk.read_text(encoding="utf-8-sig"))}
        # A baked material may add a normal map absent from the original template.
        for part in vehicle.parts:
            original.setdefault(f"{part}_n".casefold(), f"{part}_n.tga")
        output = ['name:t="user"']
        written = {}
        pixels = 0
        for index, (kind, fields) in enumerate(rules):
            texture = manifest.parent / safe_path(fields["to"])
            if texture.suffix.lower() not in (".dds", ".tga"):
                raise ValueError(tr("支持 TGA 和 DDS 贴图，遇到不支持的文件", "Supported skin textures are TGA and DDS. Found") + f": {texture}")
            # Keep recognised part names stable so the model's paint scopes survive importing.
            filename = original.get(source_name(fields), f"extra_{index:03d}.tga")
            if filename in written and written[filename] != texture:
                raise ValueError(tr("同一纹理通道存在冲突映射", "Conflicting maps for the same texture slot") + f": {filename}")
            if filename not in written:
                with open_member(texture, 512 * 1024**2) as stream, open_texture(stream, dds=texture.suffix.lower() == ".dds") as image:
                    pixels += image.width * image.height
                    if (image.format != texture.suffix[1:].upper() or image.width * image.height > 8192**2
                            or pixels > 8 * 8192**2):
                        raise ValueError(tr("贴图类型与扩展名不符，或超出尺寸限制", "Unsupported texture format or size") + f": {texture}")
                    # TGA has no DDS block compression. Keep the alpha mask when converting.
                    image.convert("RGBA").save(stage / filename)
                written[filename] = texture
            normalized = dict(fields, to=filename)
            output.append(kind + " {\n" + "".join(f'  {k}:t="{v}"\n' for k, v in normalized.items()) + "}")
        (stage / vehicle.blk.name).write_text("\n\n".join(output) + "\n", encoding="utf-8")
        config = dict(vehicle.config, model=str(vehicle.model), template=".", blk=vehicle.blk.name,
                      community_base=source.stem)
        if config.get("tiled_cutout") and config["tiled_cutout"] + ".tga" not in written:
            config.pop("tiled_cutout")
        (stage / "vehicle.json").write_text(json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
        Vehicle(stage / "vehicle.json")
        saved = cache / uuid.uuid4().hex
        stage.rename(saved)
    return Vehicle(saved / "vehicle.json")


def install_skin(model, layers, game):
    game = Path(game).resolve()
    if not is_game(game):
        raise ValueError(tr("请在设置中选择战争雷霆游戏目录。", "Select a War Thunder game folder in Settings."))
    home = game / "UserSkins"
    if home.resolve() != home:
        raise ValueError(tr("UserSkins 必须位于所选游戏目录以内。", "UserSkins must be inside the selected game folder."))
    # Validate a manually supplied vehicle file too, before copying anything to the game.
    texture_rules(model.vehicle.blk.read_text(encoding="utf-8-sig"))
    home.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".livery-", dir=home) as temp:
        staged = Path(temp) / "complete"
        bake_skin(model, layers, staged)
        vehicle_id = re.sub(r"[^\w.-]+", "_", model.vehicle.blk.stem)[:60]
        target = home / f"LiveryStudio_{vehicle_id}_{uuid.uuid4().hex[:12]}"
        if target.exists() or home.resolve() != home:
            raise FileExistsError(target)
        staged.rename(target)
        return target


def run_job(studio, title, task, finished):
    import tkinter as tk
    from tkinter import messagebox, ttk

    if studio.busy:
        return
    studio.busy = True
    dialog = tk.Toplevel(studio.window)
    dialog.title(title)
    dialog.transient(studio.window)
    dialog.protocol("WM_DELETE_WINDOW", lambda: None)
    ttk.Label(dialog, text=title, padding=18).pack(fill="x")
    progress = ttk.Progressbar(dialog, mode="indeterminate", length=250)
    progress.pack(padx=18, pady=(0, 18))
    progress.start()
    dialog.grab_set()
    replies = queue.Queue()

    def worker():
        try:
            replies.put(task())
        except Exception as error:
            replies.put(error)

    def finish():
        try:
            result = replies.get_nowait()
        except queue.Empty:
            studio.window.after(100, finish)
            return
        progress.stop()
        dialog.destroy()
        studio.busy = False
        try:
            if isinstance(result, Exception):
                raise result
            finished(result)
        except Exception as error:
            messagebox.showerror(tr("操作失败", "Operation failed"), str(error), parent=studio.window)

    threading.Thread(target=worker, daemon=True).start()
    studio.window.after(100, finish)


def import_skin(studio, source=None):
    from tkinter import filedialog

    if studio.busy:
        return
    if source is None:
        source = filedialog.askopenfilename(parent=studio.window,
            title=tr("选择社区涂装 ZIP 或文件夹中的 BLK", "Open a community skin ZIP or a BLK in its folder"),
            filetypes=[(tr("社区涂装", "Community skin"), "*.zip *.blk")])
    if source:
        vehicle = studio.model.vehicle
        def ready(imported):
            if studio.replace_project(imported, []):
                studio.message.set(tr("社区底图已载入，可以添加贴花或保存方案。",
                                      "Community skin loaded. Add a decal or save your project."))
            else:
                # Only remove the private files this cancelled import just created.
                for name in (*imported.files, imported.blk.name, "vehicle.json"):
                    (imported.template / name).unlink()
                imported.template.rmdir()
        run_job(studio, tr("准备社区涂装", "Preparing community skin"),
                lambda: prepare_community_skin(vehicle, source), ready)


def install_current(studio):
    from tkinter import messagebox
    from studio_preferences import get_game_path, open_settings

    if studio.busy:
        return
    game = get_game_path()
    if not game or not is_game(game):
        settings = open_settings(studio.window)
        studio.window.wait_window(settings)
        if not settings.settings_saved:
            return
        game = get_game_path()
        if not game or not is_game(game):
            return
    model, layers = studio.model, copy.deepcopy(studio.layers)
    def ready(target):
        notice = tr("在游戏的载具自定义界面刷新「用户涂装」，再选择新文件夹名。",
                    "Refresh User Skins in the vehicle customization menu and select the new folder name.")
        studio.message.set(f"{notice}  {target.name}")
        messagebox.showinfo(tr("涂装已安装", "Skin installed"), f"{target}\n\n{notice}", parent=studio.window)
    run_job(studio, tr("烘焙并安装涂装", "Baking and installing skin"),
            lambda: install_skin(model, layers, game), ready)
