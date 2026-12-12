"""Exercise the desktop editor and export on the unpacked PLZ-05."""
import tempfile
import tkinter as tk
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageTk

from projection import ROOT, Model, Vehicle, read_project
from skin_studio import white_glb_from_obj, write_glb
from studio_editor import ALL, Studio
from uv_map import load_glb


def check_white_extraction(temporary):
    obj = temporary / "lod0.obj"
    white = temporary / "white.glb"
    obj.write_text("mtllib lod0.mtl\nv 0 0 0\nv 1 0 0\nv 0 1 0\n"
                   "vt 0.25 0.125\nvt 1 0\nvt 0 1\n"
                   "g hull\nusemtl shader\nf 1/1 2/2 3/3\n"
                   "g lamp\nusemtl glass\nf 1/1 3/3 2/2\n", encoding="utf-8")
    obj.with_suffix(".mtl").write_text("newmtl shader\nmap_Kd textures/plz_05_body_c.dds\n"
                                       "newmtl glass\n", encoding="utf-8")
    white_glb_from_obj(obj, white)
    meshes, texture_files = load_glb(str(white), studio=True)
    assert not texture_files and list(meshes) == ["hull", "lamp"]
    assert meshes["hull"][0][0].startswith("plz_05_body_c") and meshes["lamp"][0][0] == "glass"
    assert meshes["hull"][0][1][0] == ((0.25, 0.875), (0, 0, 0))
    vehicle = Vehicle("plz05")
    reopened = Model(Vehicle({**vehicle.config, "model": str(white)}))
    assert reopened.part.tolist() == [vehicle.parts.index("plz_05_body"), -1]


def check():
    window = tk.Tk()
    window.geometry("1160x740")
    try:
        with tempfile.TemporaryDirectory() as temporary:
            check_white_extraction(Path(temporary))
            exercise(window, Path(temporary))
    finally:
        window.destroy()


def exercise(window, temporary):
    vehicle = Vehicle("plz05")
    studio = Studio(window, Model(vehicle))
    window.geometry("1160x740")
    errors = []
    window.report_callback_exception = lambda kind, error, trace: errors.append(error)
    window.update()
    canvas = studio.canvas
    assert studio.empty_layers.winfo_ismapped() and studio.export_button.instate(["disabled"])
    assert not studio.properties.winfo_ismapped()
    assert studio.undo_button.instate(["disabled"]) and studio.redo_button.instate(["disabled"])

    def event(kind, xpos, ypos, **options):
        canvas.event_generate(kind, x=int(xpos), y=int(ypos), **options)
        window.update()
        if errors:
            raise errors[0]

    def pixels(attachment, components, dtype):
        data = studio.viewport.scene.read(attachment=attachment, components=components, dtype=dtype)
        width, height = studio.viewport.size
        return np.frombuffer(data, dtype).reshape(height, width, components)

    def choose(mask):
        rows, cols = np.nonzero(mask)
        assert len(rows), "Expected visible surface or decal"
        center = np.argmin((rows-np.median(rows))**2 + (cols-np.median(cols))**2)
        return int(cols[center]), int(rows[center])

    with patch("studio_editor.filedialog.askopenfilename", side_effect=[str(vehicle.model), str(vehicle.blk)]):
        studio.import_vehicle()
    assert studio.model.vehicle.model == vehicle.model
    assert len(studio.model.meshes) > 100
    assert studio.model.slot("plz_05_turret_c") == vehicle.parts.index("plz_05_turret")
    assert studio.model.opposite("网格/wheel_l_01") == "网格/wheel_r_01"
    sample = ROOT/"preview/projection/炮塔转角示例.json"
    with patch("studio_editor.filedialog.askopenfilename", return_value=str(sample)):
        studio.load()
    assert len(studio.layers) == 1
    with patch("studio_editor.filedialog.askopenfilename", return_value=str(ROOT/"vehicles/plz05.json")):
        studio.import_vehicle()
    assert not studio.layers and studio.model.vehicle.name == "PLZ-05"
    scope = "材质/plz_05_turret"
    studio.part.set(scope)
    studio.parts.event_generate("<<ComboboxSelected>>")
    studio.view.set("右侧")
    studio.preset()
    window.update()
    surface = pixels(2, 4, "f4")
    xpos, ypos = choose(surface[:, :, 3] > 0)
    assert np.all(studio.model.part[surface[:, :, 3][surface[:, :, 3] > 0].astype(int)-1]
                  == vehicle.parts.index("plz_05_turret"))
    asset = temporary/"测试素材.png"
    Image.new("RGBA", (120, 64), (211, 24, 105, 255)).save(asset)
    with patch("studio_editor.filedialog.askopenfilename", return_value=str(asset)):
        studio.add()
    event("<ButtonPress-1>", xpos, ypos)
    event("<ButtonRelease-1>", xpos, ypos)
    assert studio.layers[0]["scope"] == scope
    assert studio.properties.winfo_ismapped()
    assert studio.listbox.item("0", "image") and studio.listbox.item("0", "values") == ("贴花",)
    assert studio.export_button.instate(["!disabled"]) and studio.opacity_entry.instate(["disabled"])
    first = studio.layers[0]["x"]
    event("<ButtonPress-1>", xpos, ypos)
    event("<B1-Motion>", xpos+12, ypos)
    event("<ButtonRelease-1>", xpos+12, ypos)
    assert studio.layers[0]["x"] != first
    event("<MouseWheel>", xpos, ypos, delta=120, state=1)
    event("<MouseWheel>", xpos, ypos, delta=120, state=4)
    assert studio.layers[0]["width"] == 224 and studio.layers[0]["angle"] == 5
    studio.mirror.set(True)
    studio.set_mirror()
    studio.view.set("左侧")
    studio.preset()
    window.update()
    xpos, ypos = choose(pixels(1, 1, "i4")[:, :, 0] == -1)
    assert studio.viewport.pick(xpos, ypos)[2] == -1
    event("<ButtonPress-1>", xpos, ypos)
    event("<B1-Motion>", xpos+8, ypos)
    event("<ButtonRelease-1>", xpos+8, ypos)
    frozen = studio.layers[0].copy()
    event("<ButtonPress-3>", xpos, ypos)
    event("<B3-Motion>", xpos+34, ypos+12)
    event("<ButtonRelease-3>", xpos+34, ypos+12)
    assert studio.view.get() == "自由轨道" and studio.camera != tuple(frozen["camera"])
    assert np.any(pixels(1, 1, "i4") == -1) and studio.layers[0] == frozen
    event("<ButtonPress-2>", xpos, ypos)
    event("<B2-Motion>", xpos+5, ypos+6)
    event("<ButtonRelease-2>", xpos+5, ypos+6)
    event("<MouseWheel>", xpos, ypos, delta=120)
    studio.reanchor()
    xpos, ypos = choose(pixels(2, 4, "f4")[:, :, 3] > 0)
    event("<ButtonPress-1>", xpos, ypos)
    event("<ButtonRelease-1>", xpos, ypos)
    assert studio.layers[0]["view"] == "自由轨道"
    studio.duplicate()
    studio.listbox.focus_force()
    studio.listbox.event_generate("<Down>")
    window.update()
    assert studio.selected == 0 and studio.listbox.selection() == ("0",)
    studio.listbox.event_generate("<Up>")
    window.update()
    assert studio.selected == 1 and studio.listbox.selection() == ("1",)
    studio.reorder(-1)
    studio.remove()
    studio.history()
    assert len(studio.layers) == 2
    studio.history(True)
    assert len(studio.layers) == 1
    plan = temporary/"方案.json"
    with patch("studio_editor.filedialog.asksaveasfilename", return_value=str(plan)):
        assert studio.save()
    with patch("studio_editor.filedialog.askopenfilename", return_value=str(plan)):
        studio.load()
    assert studio.layers == read_project(plan)["layers"] and len(studio.layers[0]["camera"]) == 6
    studio.whole()
    window.update()
    assert studio.part.get() == ALL

    import studio_editor
    destination = temporary/"export"
    original = studio_editor.export_project
    finished = tk.BooleanVar()

    def wait_export():
        if studio.busy:
            window.after(50, wait_export)
        else:
            finished.set(True)

    with (patch.object(studio_editor, "export_project", side_effect=lambda model, layers, _, *args: original(model, layers, destination, *args)),
          patch("studio_editor.messagebox.askyesno", return_value=False),
          patch("studio_editor.messagebox.showerror", side_effect=lambda title, msg: errors.append(RuntimeError(msg)))):
        studio.export()
        wait_export()
        window.wait_variable(finished)
    if errors:
        raise errors[0]
    assert studio.proof_ready and studio.proof.get()
    assert (destination/"回贴_左侧.png").is_file()
    skin = destination/"PLZ05_projection"
    for filename, size in vehicle.files.items():
        with Image.open(skin/filename) as image:
            assert image.size == size
        identical = (skin/filename).read_bytes() == (vehicle.template/filename).read_bytes()
        assert identical == (filename != "plz_05_turret.tga"), filename
    assert (skin/vehicle.blk.name).read_bytes() == vehicle.blk.read_bytes()
    with Image.open(destination/"plz_05_turret.png") as overlay:
        assert overlay.getbbox()
    for side in ("右侧", "左侧"):
        with Image.open(destination/f"回贴_{side}.png") as proof:
            color = np.asarray(proof).astype(int)
            assert np.sum(np.all(abs(color-[211, 24, 105]) < 6, axis=2)) > 50, side
    assert read_project(destination/"方案.json")["vehicle"] == vehicle.config
    white = temporary/"导入白模.glb"
    write_glb(studio.model, white)
    with patch("studio_editor.filedialog.askopenfilename", side_effect=[str(white), str(vehicle.blk)]):
        studio.import_vehicle()
    assert studio.model.meshes == Model(vehicle).meshes
    assert len(studio.model.xyz) == 196618
    studio.part.set("网格/wheel_l_01")
    studio.isolate()
    window.update()
    faces = pixels(2, 4, "f4")[:, :, 3]
    visible = faces[faces > 0].astype(int)-1
    assert len(visible) and np.all(studio.model.group[visible] == studio.model.meshes.index("wheel_l_01"))
    studio.whole()
    studio.view.set("右侧")
    studio.preset()
    window.update()
    width, height = studio.viewport.size
    fit = min(width/1600, height/960)
    xpos, ypos = round(width/2+(435-800)*fit), round(height/2+(585-480)*fit)
    studio.pick_block(0)
    event("<ButtonPress-1>", xpos, ypos)
    event("<ButtonRelease-1>", xpos, ypos)
    panel = studio.scope
    assert panel.startswith("面板/") and studio.block_scope == panel
    allowed = studio.model.scoped_faces(panel)
    assert len(np.unique(studio.model.blocks.ids[allowed, 1])) == 3
    preview = studio.preview
    assert preview.winfo_ismapped() and preview.summary.cget("text") == "1 个面板 · 3 个 UV 岛"
    originals = [image.tobytes() for image, _ in preview.views]
    pair = studio.model.blocks.ids[allowed[0]]
    for col, (image, blocks) in enumerate(preview.views):
        x, y = choose(np.all(blocks == pair, axis=2))
        canvas2 = preview.canvases[col]
        assert int(canvas2.cget("bd")) == int(canvas2.cget("highlightthickness")) == 0
        canvas2.event_generate("<Motion>", x=x, y=y)
        window.update()
        assert tuple(pair) in preview.hit and "UV 岛" in preview.hint.cget("text")
        other, other_blocks = preview.views[1-col]
        shown = np.asarray(ImageTk.getimage(preview.canvases[1-col].photo).convert("RGB"))
        same = np.all(other_blocks == pair, axis=2)
        assert same.any() and np.array_equal(shown[same], np.asarray(other)[same])
        assert np.any(shown != np.asarray(other))
        canvas2.event_generate("<Leave>")
        window.update()
        assert not preview.hit and ImageTk.getimage(canvas2.photo).convert("RGB").tobytes() == image.tobytes()
    effect = preview.canvases[1]
    effect.event_generate("<ButtonPress-3>", x=65, y=50)
    effect.event_generate("<B3-Motion>", x=105, y=70)
    effect.event_generate("<ButtonRelease-3>", x=105, y=70)
    window.update()
    rotated = [image.tobytes() for image, _ in preview.views]
    assert studio.view.get() == "自由轨道" and rotated[0] == originals[0] and rotated[1] != originals[1]
    studio.view.set("右侧")
    studio.preset()
    window.update()
    face_map = pixels(2, 4, "f4")[:, :, 3]
    assert np.isin(face_map[face_map > 0].astype(int)-1, allowed).all()
    xpos, ypos = choose(face_map > 0)
    with patch("studio_editor.filedialog.askopenfilename", return_value=str(asset)):
        studio.add()
    event("<ButtonPress-1>", xpos, ypos)
    event("<ButtonRelease-1>", xpos, ypos)
    assert studio.layers[0]["scope"] == panel
    painted = [image.tobytes() for image, _ in preview.views]
    for image, _ in preview.views:
        rgb = np.asarray(image).astype(int)
        assert np.any(np.all(abs(rgb - [211, 24, 105]) < 6, axis=2))
    studio.whole()
    window.update()
    studio.isolate_block(panel)
    window.update()
    assert studio.selected is None and [image.tobytes() for image, _ in preview.views] == painted
    studio.listbox.selection_set("0")
    window.update()
    studio.remove()
    window.update()
    assert [image.tobytes() for image, _ in preview.views] == originals
    studio.history()
    window.update()
    assert [image.tobytes() for image, _ in preview.views] == painted
    with patch("studio_editor.filedialog.asksaveasfilename", return_value=str(plan)):
        assert studio.save()
    with patch("studio_editor.filedialog.askopenfilename", return_value=str(plan)):
        studio.load()
    assert studio.block_scope == panel and studio.scope == panel
    studio.pick_block(1)
    event("<ButtonPress-1>", xpos, ypos)
    event("<ButtonRelease-1>", xpos, ypos)
    assert studio.scope.startswith("UV岛/")
    assert len(preview.members[1]) == 1
    studio.show_mask()
    window.update()
    dialog = next(child for child in window.winfo_children() if isinstance(child, tk.Toplevel))
    save_mask = next(button for row in dialog.winfo_children() for button in row.winfo_children()
                     if button.cget("text") == "导出蒙版 PNG")
    path = temporary/"mask.png"
    with patch("studio_editor.filedialog.asksaveasfilename", return_value=str(path)):
        save_mask.invoke()
    with Image.open(path) as saved_mask:
        assert saved_mask.size == (2048, 2048) and saved_mask.getbbox()
        assert saved_mask.tobytes() == studio.model.block_mask(studio.scope)[1].tobytes()
    dialog.destroy()
    studio.whole()
    studio.view.set("右侧")
    studio.preset()
    window.update()
    def design_click(xpos, ypos):
        event("<ButtonPress-1>", round(width/2+(xpos-800)*fit), round(height/2+(ypos-480)*fit))
        event("<ButtonRelease-1>", round(width/2+(xpos-800)*fit), round(height/2+(ypos-480)*fit))
    studio.combine()
    design_click(435,585)
    design_click(435,585)
    assert not studio.draft and not preview.winfo_ismapped()
    design_click(435,585)
    studio.pick_block(1)
    design_click(365,720)
    design_click(365,720)
    assert len(studio.draft) == 1
    design_click(365,720)
    draft = studio.draft.copy()
    atlas_names = set(preview.parts.cget("values"))
    assert atlas_names == {"plz_05_body", "plz_05_turret"} and preview.parts.winfo_ismapped()
    preview.parts.set("plz_05_body")
    preview.parts.event_generate("<<ComboboxSelected>>")
    window.update()
    assert set(np.unique(preview.views[0][1][:, :, 0])) - {-1} == {
        block for block, name in preview.panel_parts.items() if name == "plz_05_body"}
    turret = [block for block, name in preview.panel_parts.items() if name == "plz_05_turret"]
    x, y = choose(np.isin(preview.views[1][1][:, :, 0], turret))
    preview.canvases[1].event_generate("<Motion>", x=x, y=y)
    window.update()
    assert preview.parts.get() == "plz_05_turret" and preview.hit and studio.draft == draft
    preview.canvases[1].event_generate("<Leave>")
    studio.group_name.set("炮塔与裙板")
    studio.apply_combo()
    window.update()
    combo = studio.scope
    assert len(combo) == 2 and isinstance(combo, tuple)
    assert studio.model.opposite(combo) is None
    paired = studio.model.opposite(panel)
    assert paired and set(studio.model.opposite((panel, paired))) == {panel, paired}
    assert set(studio.model.block_masks(combo)) == {"plz_05_body","plz_05_turret"}
    values = pixels(2,4,"f4")[:,:,3]
    faces = values[values > 0].astype(int)-1
    assert len(faces) and np.isin(faces, studio.model.scoped_faces(combo)).all()
    studio.selected = 0
    studio.assign_scope()
    window.update()
    assert studio.layers[0]["scope"] == combo and np.any(pixels(1,1,"i4") != 0)
    with patch("studio_editor.filedialog.asksaveasfilename", return_value=str(plan)):
        assert studio.save()
    studio.whole()
    with patch("studio_editor.filedialog.askopenfilename", return_value=str(plan)):
        studio.load()
    assert studio.scope == combo == studio.groups["炮塔与裙板"] == studio.layers[0]["scope"]
    studio.whole()
    studio.view.set("右侧")
    studio.preset()
    studio.pick_block(0)
    design_click(435, 585)
    assert studio.block_scope is None, "A saved panel must be unavailable in the picker"
    studio.combine()
    design_click(435, 585)
    design_click(365, 720)
    assert not studio.draft, "A new area cannot claim saved panels or panels containing saved UV islands"
    studio.pick_block(1)
    design_click(435, 585)
    assert not studio.draft, "Switching to UV islands must not bypass a saved panel"

    studio.part.set("组合/炮塔与裙板")
    studio.isolate()
    studio.combine()
    studio.group_name.set("重复选区")
    studio.apply_combo()
    assert "重复选区" not in studio.groups, "A new name must not duplicate a reserved area"
    studio.group_name.set("炮塔与裙板")
    design_click(435, 585)
    assert panel not in studio.draft and len(studio.draft) == 1, "The original area can release its panel"
    studio.apply_combo()
    assert studio.layers[0]["scope"] == studio.groups["炮塔与裙板"]
    studio.whole()
    studio.combine()
    design_click(435, 585)
    assert studio.draft == {panel}, "A released panel must become available again"
    with patch("studio_editor.messagebox.askyesnocancel", return_value=False):
        studio.replace_project(vehicle, [])
    studio.view.set("右侧")
    studio.preset()
    studio.pick_block(0)
    design_click(435, 585)
    panel = studio.scope
    assert studio.dirty and studio.apply_button.instate(["!disabled"])
    studio.group_name.set("侧板")
    with patch("studio_editor.filedialog.asksaveasfilename", return_value=""):
        assert not studio.save() and studio.single_pick
    with patch("studio_editor.filedialog.asksaveasfilename", return_value=str(plan)):
        assert studio.save()
    assert read_project(plan)["groups"] == {"侧板": (panel,)} and not studio.layers
    studio.show_regions()
    window.update()
    marked = np.isin(pixels(2, 4, "f4")[:, :, 3], studio.model.scoped_faces(panel) + 1)
    xpos, ypos = choose(marked)
    red, green, blue = map(int, studio.viewport.display.read((xpos, ypos, 1, 1), components=3, alignment=1))
    assert green > blue > red
    event("<ButtonPress-1>", xpos, ypos)
    assert studio.active_group == "侧板" and not studio.region_overview
    studio.whole()
    studio.pick_block(1)
    design_click(365, 720)
    island = studio.scope
    studio.group_name.set("裙板")
    studio.apply_button.invoke()
    assert studio.region_overview and studio.groups["裙板"] == (island,)
    with patch("studio_editor.filedialog.asksaveasfilename", return_value=str(plan)):
        assert studio.save()
    with patch("studio_editor.filedialog.askopenfilename", return_value=str(plan)):
        studio.load()
    assert studio.region_overview and len(studio.groups) == 2 and not studio.layers and not studio.dirty
    image_path = temporary/"分区参考图.png"
    with patch("studio_editor.filedialog.asksaveasfilename", return_value=str(image_path)):
        studio.export_regions()
    window.update()
    assert studio.viewport.size == (canvas.winfo_width(), canvas.winfo_height())
    with Image.open(image_path) as sheet:
        assert sheet.format == "PNG" and sheet.width >= 1440
        rgb = np.asarray(sheet).astype(int)
        assert np.count_nonzero((rgb[150:, :, 1] - rgb[150:, :, 0]) > 55) > 100
        assert np.count_nonzero((rgb[150:, :, 0] - rgb[150:, :, 2]) > 75) > 100
    studio.combine()
    window.update()
    available = pixels(2, 4, "f4")[:, :, 3]
    xpos, ypos = choose(available > 0)
    event("<ButtonPress-1>", xpos, ypos)
    assert studio.draft
    studio.group_name.set("补充分区")
    with patch("studio_editor.filedialog.asksaveasfilename", return_value=str(plan)):
        studio.group_entry.focus_force()
        studio.group_entry.event_generate("<Control-s>")
        window.update()
    assert len(read_project(plan)["groups"]) == 3 and not studio.dirty
    studio.history()
    assert "补充分区" not in studio.groups
    studio.history(True)
    assert "补充分区" in studio.groups
    studio.whole()
    studio.tabs.select(studio.regions_tab)
    studio.combine()
    window.update()
    xpos, ypos = choose(pixels(2, 4, "f4")[:, :, 3] > 0)
    event("<ButtonPress-1>", xpos, ypos)
    draft = tuple(sorted(studio.draft))
    studio.group_name.set("新贴花区域")
    studio.tabs.select(0)
    window.update()
    assert draft and studio.add_button.cget("text") == "保存分区并贴花" and studio.exit_tool.winfo_ismapped()
    with patch("studio_editor.filedialog.askopenfilename", return_value=""):
        studio.add_button.invoke()
    assert tuple(sorted(studio.draft)) == draft and studio.group_name.get() == "新贴花区域"
    with patch("studio_editor.filedialog.askopenfilename", return_value=str(asset)):
        studio.add_button.invoke()
    window.update()
    assert studio.groups["新贴花区域"] == studio.scope == draft and studio.pending
    xpos, ypos = choose(pixels(2, 4, "f4")[:, :, 3] > 0)
    event("<ButtonPress-1>", xpos, ypos)
    assert studio.layers[-1]["scope"] == draft and not studio.exit_tool.winfo_ismapped()

    model = studio.model
    scheme = read_project(ROOT/"preview/projection/明昼试验机.json")
    tail = next(layer for layer in scheme["layers"] if layer.get("scope") == "网格/ex_armor_l_02" and layer.get("mirror"))
    twin = model.opposite(tail["scope"])
    faces = np.concatenate([model.scoped_faces(side) for side in (tail["scope"], twin)])
    studio.isolate_block(tuple(model.blocks.names[1][i] for i in np.unique(model.blocks.ids[faces, 1])))
    window.update()
    indices, counts = np.unique(preview.coverage[:, 0], return_counts=True)
    flat_image, blocks = preview.views[0]
    shared = indices[(counts == 2) & (blocks[:, :, 0].ravel()[indices] >= 0)]
    assert shared.size
    y, x = divmod(int(shared[len(shared)//2]), flat_image.width)
    preview.canvases[0].event_generate("<Motion>", x=x, y=y)
    window.update()
    assert len(preview.hit) == 2 and "共用贴图" in preview.hint.cget("text")
    studio.viewport.render(model.fitted("车尾", twin), twin, [dict(tail, mirror=False), tail], (400, 240))
    assert np.any(np.frombuffer(studio.viewport.picks.read(), "i4") == -2)
    print("PASS: OBJ/GLB import, old and new projects, part isolation, surface drag, transforms, mirror,")
    print("      orbit/pan/zoom, linked UV and model previews, zero-layer regions, PNG guide, GPU proof and game TGAs")


if __name__ == "__main__":
    check()
