"""Check reversible UI translation, stable editing IDs and the scan/install path."""
import os
import tkinter as tk
from pathlib import Path
from tempfile import TemporaryDirectory
from tkinter import ttk
from unittest.mock import patch

from extract_white_model import detect_game
from studio_preferences import (SAFETY, bind_choice, get_game_path, get_language, localize_window,
                                open_settings, save_settings, tr)


def check():
    with TemporaryDirectory() as tmp, patch.dict(os.environ, {"WT_LIVERY_STUDIO_SETTINGS": str(Path(tmp) / "prefs.json")}):
        game = Path(tmp) / "自定义游戏位置"
        (game / "content").mkdir(parents=True)
        (game / "aces.vromfs.bin").touch()
        root = tk.Tk()
        root.withdraw()
        try:
            # Exercise first launch with different display languages without changing Windows settings.
            def display_language(lang_id, locale_name):
                if os.name == "nt":
                    return patch("ctypes.windll.kernel32.GetUserDefaultUILanguage", return_value=lang_id)
                return patch("locale.getlocale", return_value=(locale_name, "UTF-8"))

            with display_language(0x0409, "en_US"):
                assert get_language() == "en", "A fresh English desktop should open in English"
                save_settings(language="zh")
                assert get_language() == "zh"
                save_settings(language="auto")
                assert get_language() == "en"
            with display_language(0x0404, "zh_TW"):
                assert get_language() == "zh"
            with display_language(0x040C, "fr_FR"):
                assert get_language() == "en"
            save_settings(language="zh")
            button = ttk.Button(root, text="保存方案")
            message = tk.StringVar(root, value="已取消放置。")
            status = ttk.Label(root, textvariable=message)
            ids = ("整车", "组合/我的车", "网格/body")
            selected = tk.StringVar(root, ids[0])
            combo = ttk.Combobox(root, values=ids, textvariable=selected, state="readonly")
            bind_choice(combo, selected)
            localize_window(root)
            save_settings(language="en", game_path=game)
            assert get_game_path() == detect_game() == game
            assert button.cget("text") == "Save project"
            english_first = tk.Toplevel(root)
            english_first.title(tr("设置"))
            localize_window(english_first)
            assert status.cget("text") == "Placement cancelled." and message.get() == "已取消放置。"
            message.set("已选 2 块。可切换面板／UV 岛，或点「保存分区」。")
            assert "2 surfaces selected" in status.cget("text")
            assert tr("1 个面板 · 2 个 UV 岛") == "1 panel · 2 UV islands"
            assert tr("1 个网格") == "1 mesh"
            assert combo.cget("values") == ("Whole vehicle", "Group/我的车", "Mesh/body")
            combo.current(1)
            assert selected.get() == ids[1]
            selected.set(ids[2])
            assert combo.get() == "Mesh/body"
            authored = "我的涂装/车尾.png"
            assert tr(authored) == authored
            assert "4.3.5" in tr(*SAFETY[1])
            settings = open_settings(root)
            assert settings.title() == "Settings" and open_settings(root) is settings
            settings.destroy()
            assert not settings.settings_saved
            try:
                save_settings(game_path=game.parent)
            except ValueError:
                pass
            else:
                raise AssertionError("non-game folder accepted")
            assert get_game_path() == game
            settings = open_settings(root)
            panel, = settings.winfo_children()
            language = next(w for w in panel.winfo_children() if isinstance(w, ttk.Combobox))
            language.set("简体中文")
            save = next(w for child in panel.winfo_children() for w in child.winfo_children()
                        if isinstance(w, ttk.Button) and w.cget("text") == "Save settings")
            save.invoke()
            assert settings.settings_saved and not settings.winfo_exists()
            assert english_first.title() == "设置"
            assert combo.get() == selected.get() == "网格/body"
            assert button.cget("text") == "保存方案" and status.cget("text") == message.get()
            (game / "aces.vromfs.bin").unlink()
            assert get_game_path() == game  # a different game must never be chosen on its behalf
            with patch("extract_white_model.find_game", return_value=None):
                save_settings(game_path="")
                assert get_game_path() is None
        finally:
            root.destroy()


if __name__ == "__main__":
    check()
    print("OK - persistent settings, path validation and detection, bilingual labels and scopes")
