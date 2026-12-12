"""Check the game picker with shared geometry and a declined project switch."""
import json
import tkinter as tk
from pathlib import Path
from unittest.mock import Mock, patch

import white_model_dialog as picker


def check():
    root = tk.Tk()
    root.withdraw()
    window = tk.Toplevel(root)
    switch = Mock(return_value=False)
    config = Path(__file__).resolve().parents[1] / "vehicles/plz05.json"
    rows = [dict(name=name, id=unit, type="地面载具", model="shared")
            for name, unit in (("05式", "cn_plz_05"), ("另一车型", "cn_variant"))]
    calls = []

    def run(dialog, args, message, success):
        calls.append(args)
        success(json.dumps(rows) if args == ["--catalog"] else str(config))

    try:
        with patch.object(picker, "detect_game", return_value=config.parent), patch.object(picker.VehiclePicker, "run", run):
            dialog = picker.VehiclePicker(window, switch)
            root.update()
            assert calls == [["--catalog"]]
            dialog.query.set("地面 PLZ-05")
            assert dialog.items.get_children() == ("cn_plz_05",)
            assert dialog.items.exists("cn_variant"), "Filtering should reuse catalog rows"
            dialog.start.invoke()
            assert calls[-1] == ["--prepare", "cn_plz_05"]
            switch.assert_called_once_with(config)
            assert window.winfo_exists()
            dialog.query.set("不存在")
            assert not dialog.items.get_children() and dialog.start.instate(["disabled"])
            assert dialog.empty.winfo_manager() == "place" and "匹配 0 / 2 辆" == dialog.count.cget("text")
            dialog.clear.invoke()
            root.update()
            assert dialog.items.get_children() == ("cn_plz_05", "cn_variant") and not dialog.empty.winfo_manager()
            assert dialog.clear.instate(["disabled"]) and dialog.count.cget("text") == "共 2 辆"
            dialog.query.set("另一车型")
            dialog.keyword.focus_force()
            dialog.keyword.event_generate("<Down>")
            root.update()
            assert window.focus_get() == dialog.items and dialog.items.focus() == "cn_variant"
            with patch.object(picker, "OUTPUT", config.parent), patch.object(
                    picker.filedialog, "asksaveasfilename", return_value=str(config.with_name("test.glb"))):
                dialog.save.invoke()
            assert calls[-1][0:2] == ["--model", "cn_variant"]
            dialog.show_catalog(json.dumps([rows[1]]))
            assert not dialog.items.exists("cn_plz_05") and dialog.selected() == rows[1]
            switch.return_value = True
            dialog.start.invoke()
            assert not window.winfo_exists()
    finally:
        root.destroy()
    print("OK - automatic scan, localized search, empty results, clear, keyboard selection, export and protected switch")


if __name__ == "__main__":
    check()
