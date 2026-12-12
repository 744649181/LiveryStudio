"""Per-user studio settings and display-only localisation for Tk windows."""
import ctypes
import json
import locale
import os
import tempfile
import weakref
from functools import lru_cache
from pathlib import Path
from threading import Lock

from studio_i18n import TEXT, english


LANGUAGES = {"auto": "跟随系统 / System", "zh": "简体中文", "en": "English"}
_settings_lock = Lock()
_windows = weakref.WeakSet()
_english_labels = {translated: original for original, translated in TEXT.items()}
WIKI = "https://wiki.warthunder.com/cdk/creation_camo"
TERMS = "https://legal.gaijin.net/en/termsofservice"
SAFETY = (
    ("本程序是独立的本地涂装工具。它从所选游戏目录读取模型与贴图，将自定义涂装安装到 UserSkins。无需游戏账号或密码。",
     "Livery Studio is an independent local tool. It reads models and textures from the selected game folder and installs custom skins in UserSkins. No game login or password is required."),
    ("战争雷霆官方提供 UserSkins 用户涂装流程。第三方工具与 Agent 的使用另受现行服务条款约束。根据第 4.3.5 条，使用游戏、服务或用户内容开发、测试或运行 AI 等须取得 Gaijin 明确书面授权。可用自制且有使用权的独立样例体验 Agent。",
     "War Thunder documents a UserSkins workflow. Third-party tools and agents remain subject to the current Terms of Service. Section 4.3.5 requires express written authorization from Gaijin to use game, service or user content to develop, test or operate AI technologies. Try the agent with independent sample assets you created and may use."),
    ("请保管好账号和本地文件，仅打开可信来源的素材。在适用法律允许的范围内，作者不承担因使用本程序造成的账号或财产损失。",
     "Keep your account and files secure and open materials from trusted sources. To the extent permitted by applicable law, the author accepts no liability for account or property loss resulting from use of this tool."),
)


def settings_path():
    override = os.environ.get("WT_LIVERY_STUDIO_SETTINGS")
    return Path(override) if override else Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "LiveryStudio" / "settings.json"


def _read(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, UnicodeError, ValueError):
        return {}


@lru_cache(maxsize=2)
def _language_preference(path):
    value = _read(path).get("language")
    return value if isinstance(value, str) and value in LANGUAGES else "auto"


def get_language_preference():
    return _language_preference(settings_path())


def get_language():
    preference = get_language_preference()
    if preference != "auto":
        return preference
    if os.name == "nt":
        # The primary LANGID covers Chinese display languages across regions.
        lang_id = ctypes.windll.kernel32.GetUserDefaultUILanguage()
        return "zh" if lang_id & 0x3ff == 0x04 else "en"
    language = locale.getlocale()[0] or ""
    return "zh" if language.lower().split("_")[0].split("-")[0] == "zh" else "en"


def tr(text, en=None):
    if not isinstance(text, str) or get_language() == "zh":
        return text
    return en if en is not None else english(text)


def get_game_path():
    """Respect an explicit choice even if the disk is offline. Never silently switch games."""
    saved = _read(settings_path()).get("game_path")
    if isinstance(saved, str) and saved:
        return Path(saved)
    from extract_white_model import find_game
    return find_game()


def get_personal_assets_dir() -> Path:
    """Return the user's persistent personal asset library directory (auto-created on demand)."""
    saved = _read(settings_path()).get("personal_assets_dir")
    if isinstance(saved, str) and saved.strip():
        return Path(saved.strip()).expanduser()
    return settings_path().parent / "PersonalAssets"


def hidden_personal_assets(root: Path) -> set[str]:
    libraries = _read(settings_path()).get("hidden_personal_assets", {})
    return set(libraries.get(str(root), []))


def set_personal_asset_hidden(root: Path, rel: str, hidden: bool):
    def update(data):
        libraries = data.setdefault("hidden_personal_assets", {})
        items = set(libraries.get(str(root), []))
        if hidden:
            items.add(rel)
        else:
            items.discard(rel)
        libraries[str(root)] = sorted(items)
    _update_settings(update)


def _update_settings(update):
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with _settings_lock:
        data = _read(path)
        update(data)
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
            tmp = Path(out.name)
        try:
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)
        _language_preference.cache_clear()


def save_settings(*, language=None, game_path=None, personal_assets_dir=None):
    from extract_white_model import is_game
    changes = {}
    if game_path is not None:
        raw = str(game_path).strip()
        selected = Path(raw).expanduser().resolve() if raw else None
        if selected and not is_game(selected):
            raise ValueError(tr("请选择有效的游戏安装目录（须包含 aces.vromfs.bin 和 content）。"))
        changes["game_path"] = str(selected) if selected else ""
    if personal_assets_dir is not None:
        raw_p = str(personal_assets_dir).strip()
        if raw_p:
            pdir = Path(raw_p).expanduser().resolve()
            pdir.mkdir(parents=True, exist_ok=True)
            changes["personal_assets_dir"] = str(pdir)
        else:
            changes["personal_assets_dir"] = ""
    if language is not None:
        if not isinstance(language, str) or language not in LANGUAGES:
            raise ValueError("Unsupported language")
        changes["language"] = language
    _update_settings(lambda data: data.update(changes))
    if language is not None:
        for window in tuple(_windows):
            if window.winfo_exists():
                refresh_window(window)
                window.event_generate("<<StudioLanguageChanged>>", when="tail")


def _translation(widget, slot, text):
    state = widget.__dict__.setdefault("_livery_translations", {})
    original, shown = state.get(slot, (text, None))
    if shown != text:
        # Some call sites localise immediately, even before the first Map event.
        original = _english_labels.get(text, text) if get_language() == "en" else text
    result = tr(original)
    state[slot] = original, result
    return result


def _status_label(widget):
    """A label may translate a StringVar, while its underlying application value stays intact."""
    import tkinter as tk
    source_name = str(widget.cget("textvariable"))
    binding = getattr(widget, "_livery_status", None)
    if binding:
        binding()
        return
    display = tk.StringVar(widget)
    def sync(*_):
        display.set(tr(widget.getvar(source_name)))
    trace = widget.register(sync)
    widget.tk.call("trace", "add", "variable", source_name, "write", trace)
    widget.configure(textvariable=display)
    widget._livery_status = sync
    def cleanup(event):
        if event.widget is widget:
            widget.tk.call("trace", "remove", "variable", source_name, "write", trace)
    widget.bind("<Destroy>", cleanup, add="+")
    sync()


def bind_choice(combo, raw_variable):
    """Refresh translated options, keeping the engine's original IDs in raw_variable."""
    import tkinter as tk
    binding = getattr(combo, "_livery_choice", None)
    if binding:
        binding()
        return
    display = tk.StringVar(combo)
    combo.configure(textvariable=display)
    choices, labels = (), ()
    def sync(*_):
        shown = tr(raw_variable.get())
        if display.get() != shown:
            display.set(shown)
    def refresh():
        nonlocal choices, labels
        current = tuple(combo.cget("values") or ())
        if current != labels:
            choices = current
        labels = tuple(tr(key) for key in choices)
        combo.configure(values=labels)
        sync()
    token = raw_variable.trace_add("write", sync)
    # Tk updates the combobox variable before it dispatches the selection event.
    # Sync it here so existing <<ComboboxSelected>> handlers see the canonical ID.
    def from_display(*_):
        shown = display.get()
        if shown in labels and tr(raw_variable.get()) != shown:
            raw_variable.set(choices[labels.index(shown)])
    display.trace_add("write", from_display)
    combo.bind("<Destroy>", lambda e: raw_variable.trace_remove("write", token) if e.widget is combo else None, add="+")
    combo._livery_choice = refresh
    refresh()


def refresh_window(window):
    import tkinter as tk
    from tkinter import ttk
    title = window.title()
    window.title(_translation(window, "title", title))
    def visit(widget):
        if isinstance(widget, (tk.Tk, tk.Toplevel)) and widget is not window:
            return
        if hasattr(widget, "_livery_choice"):
            widget._livery_choice()
        if isinstance(widget, (tk.Label, ttk.Label)) and widget.cget("textvariable"):
            _status_label(widget)
        elif isinstance(widget, (tk.Label, ttk.Label, ttk.Button, ttk.Checkbutton, ttk.Menubutton, ttk.LabelFrame)):
            text = str(widget.cget("text"))
            translated = _translation(widget, "text", text)
            if translated != text:
                widget.configure(text=translated)
        elif isinstance(widget, ttk.Notebook):
            for page in widget.tabs():
                widget.tab(page, text=_translation(widget, page, widget.tab(page, "text")))
        elif isinstance(widget, tk.Menu):
            for i in range((widget.index("end") or 0) + 1):
                if widget.type(i) in ("command", "cascade", "checkbutton", "radiobutton"):
                    widget.entryconfigure(i, label=_translation(widget, i, widget.entrycget(i, "label")))
        elif isinstance(widget, ttk.Treeview):
            for col in widget.cget("columns"):
                widget.heading(col, text=_translation(widget, col, widget.heading(col, "text")))
        for child in widget.winfo_children():
            visit(child)
    visit(window)


def localize_window(window):
    window = window.winfo_toplevel()
    if window not in _windows:
        _windows.add(window)
        window.bind("<Destroy>", lambda event: _windows.discard(window) if event.widget is window else None, add="+")
    refresh_window(window)


def open_settings(parent):
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk
    import webbrowser
    from studio_theme import theme
    parent = parent.winfo_toplevel()
    existing = parent.children.get("studio_settings")
    if existing:
        existing.lift()
        return existing
    window = tk.Toplevel(parent, name="studio_settings")
    window.settings_saved = False
    window.transient(parent)
    theme(window)
    window.title(tr("设置"))
    window.resizable(True, True)
    panel = ttk.Frame(window, padding=(22, 16))
    panel.pack(fill="both", expand=True)
    panel.columnconfigure(0, weight=1)
    ttk.Label(panel, text=tr("设置"), style="Title.TLabel").grid(row=0, column=0, sticky="w")
    lang = tk.StringVar(window, value=LANGUAGES[get_language_preference()])
    ttk.Label(panel, text="语言 / Language").grid(row=1, column=0, sticky="w", pady=(12, 4))
    ttk.Combobox(panel, textvariable=lang, values=tuple(LANGUAGES.values()), state="readonly", width=22).grid(
        row=2, column=0, sticky="w")
    ttk.Label(panel, text=tr("游戏安装目录"), style="Section.TLabel").grid(row=3, column=0, sticky="w", pady=(14, 4))
    raw = _read(settings_path()).get("game_path")
    folder = tk.StringVar(window, value=raw if isinstance(raw, str) else "")
    row = ttk.Frame(panel)
    row.grid(row=4, column=0, sticky="ew")
    row.columnconfigure(0, weight=1)
    entry = ttk.Entry(row, textvariable=folder, width=48)
    entry.grid(row=0, column=0, sticky="ew")
    def browse():
        selected = filedialog.askdirectory(title=tr("选择 War Thunder 安装目录"), parent=window,
                                           initialdir=folder.get() or str(get_game_path() or Path.home()))
        if selected:
            folder.set(selected)
    ttk.Button(row, text=tr("浏览…"), command=browse).grid(row=0, column=1, padx=(6, 0))
    hint = tr("扫描和安装共用此目录。留空自动查找。", "Scanning and installation share this folder. Leave blank for automatic detection.")
    if not folder.get():
        detected = get_game_path()
        if detected:
            hint += "\n" + tr("已检测到", "Detected") + "  " + str(detected)
    ttk.Label(panel, text=hint, style="Small.TLabel", wraplength=520).grid(row=5, column=0, sticky="w", pady=(4, 8))
    ttk.Separator(panel).grid(row=6, column=0, sticky="ew", pady=4)
    ttk.Label(panel, text=tr("安全与账号", "Safety and account information"), style="Section.TLabel").grid(
        row=7, column=0, sticky="w", pady=(4, 2))
    for n, pair in enumerate(SAFETY, 8):
        ttk.Label(panel, text=tr(*pair), wraplength=530, justify="left").grid(row=n, column=0, sticky="ew", pady=3)
    links = ttk.Frame(panel)
    links.grid(row=11, column=0, sticky="w", pady=(4, 8))
    ttk.Button(links, text=tr("官方用户涂装说明", "User skin documentation"), command=lambda: webbrowser.open(WIKI)).pack(side="left")
    ttk.Button(links, text=tr("Gaijin 服务条款", "Gaijin Terms of Service"), command=lambda: webbrowser.open(TERMS)).pack(side="left", padx=5)
    def save():
        try:
            code = next(key for key, label in LANGUAGES.items() if label == lang.get())
            edited_folder = folder.get() if folder.get() != (raw or "") else None
            save_settings(game_path=edited_folder, language=code)
        except (ValueError, OSError) as exc:
            messagebox.showerror(tr("保存失败"), str(exc), parent=window)
            entry.focus_set()
            return
        window.settings_saved = True
        window.destroy()
    footer = ttk.Frame(panel)
    footer.grid(row=12, column=0, sticky="e", pady=(6, 0))
    ttk.Button(footer, text=tr("取消", "Cancel"), command=window.destroy).pack(side="left", padx=5)
    ttk.Button(footer, text=tr("保存设置", "Save settings"), command=save, style="Go.TButton").pack(side="left")
    window.bind("<Escape>", lambda _: window.destroy())
    window.grab_set()
    return window
