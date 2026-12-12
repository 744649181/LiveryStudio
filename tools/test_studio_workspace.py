"""Exercise the responsive canvas, read-only proposal display and linked enlarged previews."""
import os
import tempfile
import tkinter as tk
from pathlib import Path

import numpy as np
from PIL import ImageGrab, ImageTk

from projection import ROOT, Model, Vehicle, read_project
from studio_editor import Studio
from studio_home import StartPage
from studio_preferences import save_settings


def check(evidence=ROOT / "work/modern_studio_acceptance"):
    evidence.mkdir(parents=True, exist_ok=True)

    def capture(window, name):
        ImageGrab.grab(window=int(window.wm_frame(), 0)).save(evidence / name)

    with tempfile.TemporaryDirectory() as temp:
        os.environ["WT_LIVERY_STUDIO_SETTINGS"] = str(Path(temp) / "settings.json")
        os.environ["LIVERY_STUDIO_SESSION_DIR"] = temp
        window = tk.Tk()
        errors = []
        window.report_callback_exception = lambda kind, exc, trace: errors.append(exc)
        try:
            home = StartPage(window)
            window.geometry("1180x680+20+20")
            window.update()
            assert home.cover.width() > 750 and home.stage.winfo_width() > window.winfo_width() * .7
            capture(window, "home-zh.png")
            save_settings(language="en")
            window.update()
            assert home.new_button.cget("text") == "New PLZ-05 project"
            capture(window, "home-en.png")
            home.destroy()

            cached = sorted((ROOT/"work/white_model_cache/vehicles").glob("bf-109b_2-*/vehicle.json"))
            studio = Studio(window, Model(Vehicle(cached[-1] if cached else "plz05")))
            window.geometry("1160x760+20+20")
            window.update()
            assert not studio.enlarge_button.winfo_ismapped()
            width = studio.canvas.winfo_width()
            studio.toggle_dock()
            window.update()
            assert studio.canvas.winfo_width() >= width + 250 and not studio.dock_shell.winfo_ismapped()
            studio.toggle_dock()
            window.update()
            assert studio.canvas.winfo_width() == width
            names = studio.model.blocks.names[0]
            chosen = [n for n in names if "/wing_r · 顶面" in n]
            scope = max(chosen or names, key=lambda name: len(studio.model.scoped_faces(name)))
            studio.view.set("车顶" if chosen else "右侧")
            studio.isolate_block(scope)
            studio.frame()
            window.update()
            assert studio.enlarge_button.winfo_ismapped()
            camera = tuple(studio.camera)
            initial = np.asarray(ImageTk.getimage(studio.photo).convert("RGB"))
            live = studio.live
            proposal = live.propose(dict(expected_revision=live.revision(), members=[scope], name="Wing study"))
            window.update()
            pending = np.asarray(ImageTk.getimage(studio.photo).convert("RGB"))
            assert not studio.groups and not studio.layers and not studio.undo_stack
            def gold(pixels):
                return np.sum((pixels[..., 0] > 150) & (pixels[..., 1] > 95) & (pixels[..., 2] < 85))
            assert gold(pending) > gold(initial) + 100, (scope, gold(initial), gold(pending))
            assert live.inspect_button.winfo_ismapped() and not studio.enlarge_button.winfo_ismapped()
            capture(window, "automatic-selection-en.png")
            studio.live.inspect_button.invoke()
            window.update()
            enlarged = studio.expanded_preview
            assert enlarged.views and enlarged.canvases[0].winfo_width() > studio.preview.canvases[0].winfo_width() * 2
            assert enlarged.canvases[0].winfo_height() > 300
            capture(enlarged.winfo_toplevel(), "selection-detail-en.png")
            enlarged.winfo_toplevel().destroy()
            live.reject(proposal["id"])
            window.update()
            assert not studio.expanded_preview and not live.pending and not studio.groups
            assert studio.enlarge_button.winfo_ismapped()
            studio.enlarge_button.invoke()
            window.update()
            assert studio.expanded_preview.views
            studio.expanded_preview.winfo_toplevel().destroy()
            restored = np.asarray(ImageTk.getimage(studio.photo).convert("RGB"))
            assert gold(restored) == gold(initial) and tuple(studio.camera) == camera and studio.scope == scope
            save_settings(language="zh")
            window.update()
            assert studio.install_button.cget("text") == "安装到游戏" and studio.scope == scope
            check_daybreak(studio)
            assert not errors, errors
            print(f"PASS: stage {width}px; detail {enlarged.views[0][0].size}; "
                  f"pending overlay {gold(pending)} pixels; original camera and scope restored. {evidence}")
        finally:
            window.destroy()


def check_daybreak(studio):
    path = ROOT / "preview/projection/明昼试验机.json"
    plan = read_project(path)
    assert studio.replace_project(Vehicle("plz05"), plan["layers"], path, plan["groups"], plan.get("active_group"))
    wheels = {i: layer["scope"].split("/")[-1] for i, layer in enumerate(studio.layers)
              if Path(layer["asset"]).stem == "轮毂环"}
    assert len(wheels) == 6
    for index, mesh in wheels.items():
        assert studio.listbox.item(str(index), "text").strip() == f"轮毂环 · {mesh}"
    index = next(i for i, mesh in wheels.items() if mesh == "wheel_r_06")
    studio.listbox.selection_set(str(index))
    studio.window.update()
    studio.block_scope = "网格/wheel_r_01"
    studio.assign_scope()
    assert studio.listbox.item(str(index), "text").strip() == "轮毂环 · wheel_r_01"
    studio.history()
    assert studio.listbox.item(str(index), "text").strip() == "轮毂环 · wheel_r_06"

    controls = studio.panel_button, studio.uv_button, studio.combo_button
    def active():
        studio.window.update()
        return tuple(widget.instate(["selected"]) for widget in controls)

    studio.whole()
    studio.pick_for_agent()
    assert active() == (True, False, False)
    studio.combo_button.invoke()
    assert active() == (True, False, True)
    studio.uv_button.invoke()
    assert active() == (False, True, True)
    studio.canvas.focus_force()
    studio.canvas.event_generate("<Escape>")
    assert active() == (False, False, False)


if __name__ == "__main__":
    check()
