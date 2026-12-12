"""Check the public launcher and start-page handoff from a foreign directory."""
import json
import subprocess
import sys
import tempfile
import tkinter as tk
from pathlib import Path
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[1]


def check():
    with tempfile.TemporaryDirectory() as outside:
        help_text = subprocess.run([sys.executable, "-S", "-X", "utf8", str(ROOT / "studio.py"), "--help"],
                                   cwd=outside, capture_output=True, encoding="utf-8", check=True).stdout
        assert all(flag in help_text for flag in ("--editor", "--pick", "--project", "--bake"))

    from studio_home import StartPage
    window = tk.Tk()
    try:
        home = StartPage(window)
        window.update()
        assert home.winfo_ismapped() and not {"numpy", "moderngl", "studio_editor"} & sys.modules.keys()
        with patch("white_model_dialog.detect_game", return_value=None):
            home.choose_vehicle()
            window.update()
            picker = window.children["game_vehicles"]
            assert window.grab_current() == picker
            home.choose_vehicle()
            assert window.children["game_vehicles"] is picker
            picker.destroy()
            assert window.grab_current() is None and home.winfo_ismapped()
        with patch("studio_home.open_editor", return_value=False) as launch:
            home.new_button.invoke()
            launch.assert_called_once_with(window, vehicle="plz05", project=None)
            with patch("studio_home.filedialog.askopenfilename", return_value=""):
                home.open_button.invoke()
            assert launch.call_count == 1 and home.winfo_ismapped()
            with patch("studio_home.filedialog.askopenfilename", return_value="方案.json"):
                home.open_button.invoke()
            launch.assert_called_with(window, vehicle=None, project="方案.json")
            launch.return_value = Mock()
            home.example_button.invoke()
            assert Path(launch.call_args.kwargs["project"]).is_file() and not home.winfo_exists()
            launch.return_value.view.set.assert_called_once_with("右前斜视")
            launch.return_value.whole.assert_called_once()
        home = StartPage(window)
        background_errors = []
        window.tk.createcommand("bgerror", background_errors.append)
        with tempfile.TemporaryDirectory() as temporary:
            invalid = Path(temporary) / "无效范围.json"
            invalid.write_text(json.dumps(dict(format="vehicle-studio-2", canvas=[1600, 960], layers=[],
                                               groups={"group": ["面板/missing"]})), encoding="utf-8")
            with patch("tkinter.messagebox.showerror") as error_dialog:
                assert not home.open(project=invalid)
                error_dialog.assert_called_once()
        window.update()
        assert home.winfo_ismapped() and not background_errors, background_errors
    finally:
        window.destroy()
    from skin_studio import main
    with tempfile.TemporaryDirectory() as missing:
        empty_app = Path(missing)
        with patch("skin_studio.__file__", str(empty_app / "tools/skin_studio.py")), \
             patch("engine_server.ROOT", empty_app), \
             patch("tkinter.Tk", side_effect=AssertionError("The default launcher fell back to Tk")):
            try:
                main([])
            except FileNotFoundError as exc:
                assert "web/dist/index.html" in str(exc)
            else:
                raise AssertionError("The default launcher accepted a missing frontend")
    print("PASS: default launcher, public CLI help and legacy home handoff")


if __name__ == "__main__":
    check()
