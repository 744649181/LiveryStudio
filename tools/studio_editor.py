"""Interactive vehicle livery editor."""
import copy
import os
import queue
import struct
import threading
import tkinter as tk
from collections import Counter
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps, ImageTk

from projection import (CANVAS, ROOT, VIEWS, Model, Vehicle, block_union, camera_axes, layer_camera,
                        read_project, reference, source, write_plan)
from skin_studio import export_project
from studio_preferences import bind_choice, localize_window, open_settings, tr
from studio_theme import ACCENT, FIELD, FONT, MUTED, STAGE, theme, title_bar
from studio_viewport import Viewport, region_color
from surface_blocks import KINDS

ALL = "整车"
FREE = "自由轨道"
ERRORS = (OSError, ValueError, KeyError, TypeError, IndexError, struct.error)


def scope_label(scope):
    return f"组合（{len(scope)} 块） · {scope[0].split('/')[-1].split(' · ')[0]}" if isinstance(scope, tuple) else scope or ALL


class SelectionPreview(ttk.Frame):
    def __init__(self, parent, schedule, *, expanded=False):
        super().__init__(parent)
        self.schedule = schedule
        self.expanded = expanded
        self.key = self.layout_key = None
        self.views = self.hit = ()
        for col in range(2):
            self.columnconfigure(col, weight=1, uniform="preview")
        self.rowconfigure(3, weight=1)
        self.heading = ttk.Frame(self)
        self.heading.grid(row=0, columnspan=2, sticky="ew")
        self.heading.columnconfigure(1, weight=1)
        ttk.Label(self.heading, text="选区预览", style="Section.TLabel").grid(row=0, column=0, sticky="w")
        self.summary = ttk.Label(self.heading, style="Small.TLabel")
        self.summary.grid(row=0, column=1, sticky="e")
        self.parts = ttk.Combobox(self, state="readonly", width=1)
        self.parts.grid(row=1, columnspan=2, sticky="ew", pady=2)
        self.parts.bind("<<ComboboxSelected>>", lambda _: schedule())
        self.canvases = []
        for col, title in enumerate(("贴图展开", "模型效果")):
            ttk.Label(self, text=title, style="Small.TLabel").grid(row=2, column=col, sticky="w")
            canvas = tk.Canvas(self, width=1, height=108, bg=STAGE, bd=0, highlightthickness=0)
            canvas.grid(row=3, column=col, sticky="nsew", padx=(0, 2) if col == 0 else (2, 0))
            canvas.create_image(0, 0, anchor="nw", tags="surface")
            canvas.bind("<Configure>", lambda _: schedule())
            canvas.bind("<Motion>", lambda event, col=col: self.hover(col, event.x, event.y))
            canvas.bind("<Leave>", lambda _: self.hover(0, -1, -1))
            self.canvases.append(canvas)
        self.hint = ttk.Label(self, style="Small.TLabel")
        self.hint.grid(row=4, columnspan=2, sticky="w", pady=(2, 0))

    def refresh(self, viewport, scope, angles, layers, proof):
        if not scope:
            if self.winfo_manager():
                self.pack_forget()
                self.key = self.layout_key = None
                self.views = self.hit = ()
            return
        if not self.winfo_manager():
            self.pack(fill="both" if self.expanded else "x", expand=self.expanded, pady=(0, 8))
        size = (min(canvas.winfo_width() for canvas in self.canvases), self.canvases[0].winfo_height())
        if min(size) <= 1 or self.key == (viewport, scope, angles, self.parts.get(), size, proof):
            return
        model = viewport.model
        faces = model.scoped_faces(scope)
        slots = tuple(np.unique(model.part[faces]))
        parts = tuple(model.vehicle.parts[slot] for slot in slots)
        if self.parts.get() not in parts:
            self.parts.set(parts[0])
        if len(parts) > 1:
            self.parts.configure(values=parts)
            self.parts.grid()
        else:
            self.parts.grid_remove()
        part = self.parts.get()
        uv_slot = slots[parts.index(part)]
        key = (viewport, scope, angles, part, size, proof)
        if not self.key or self.key[:3] != key[:3]:
            self.hit = ()
        layout_key = viewport, scope, uv_slot, size
        cached_uv = self.views[0] if self.key and layout_key == self.layout_key and self.key[-1] == proof else None
        if layout_key != self.layout_key:
            self.uv_frame, self.coverage = viewport.uv_layout(scope, size, uv_slot)
            panels, islands = model.blocks.ids[faces].T
            panel_ids, first = np.unique(panels, return_index=True)
            self.members = panel_ids, np.unique(islands)
            self.panel_parts = dict(zip(panel_ids, (model.vehicle.parts[s] for s in model.part[faces[first]])))
            self.summary.configure(text=tr(f"{len(panel_ids)} 个面板 · {len(self.members[1])} 个 UV 岛"))
            self.layout_key = layout_key
        self.views = viewport.selection_views(scope, angles, layers, size, slots, uv_slot, self.uv_frame, proof,
                                              cached_uv)
        self.key = key
        self.show_hit(self.hit if self.hit and self.panel_parts[self.hit[0][0]] == part else ())

    def hover(self, col, x, y):
        if not self.views:
            return
        image, blocks = self.views[col]
        hit = ()
        if 0 <= x < image.width and 0 <= y < image.height and blocks[y, x, 0] >= 0:
            pair = tuple(blocks[y, x])
            hit = (pair,)
            if col == 0:
                pixel = y * image.width + x
                start, end = self.coverage[:, 0].searchsorted((pixel, pixel+1))
                if start < end:
                    hit = tuple(map(tuple, self.coverage[start:end, 1:]))
            elif self.parts.get() != self.panel_parts[pair[0]]:
                self.parts.set(self.panel_parts[pair[0]])
                self.schedule()
        if hit != self.hit:
            self.show_hit(hit)

    def show_hit(self, hit):
        self.hit = hit
        hint = "悬停可对照表面，右键拖动模型可旋转。"
        if len(hit) == 1:
            panel, island = (ids.searchsorted(value) + 1 for ids, value in zip(self.members, hit[0]))
            hint = f"面板 {panel} / {len(self.members[0])}   ↔   UV 岛 {island} / {len(self.members[1])}"
        elif hit:
            panels, islands = zip(*hit)
            hint = f"此处共用贴图 · {len(set(panels))} 个面板 · {len(set(islands))} 个 UV 岛"
        self.hint.configure(text=tr(hint))
        for col, (canvas, (image, blocks)) in enumerate(zip(self.canvases, self.views)):
            if hit:
                pixels = np.array(image)
                dim = blocks[:, :, 0] >= 0
                for pair in hit:
                    dim &= np.any(blocks != pair, axis=2)
                    if col == 0:
                        same = np.all(self.coverage[:, 1:] == pair, axis=1)
                        dim.flat[self.coverage[same, 0]] = False
                pixels[dim] = pixels[dim] // 4 + [21, 26, 30]
                image = Image.fromarray(pixels)
            canvas.photo = ImageTk.PhotoImage(image, master=canvas)
            canvas.itemconfigure("surface", image=canvas.photo)


class Studio:
    def __init__(self, window, model):
        self.window, self.model = window, model
        self.viewport = Viewport(model)
        self.layers, self.saved, self.undo_stack, self.redo_stack = [], [], [], []
        self.path = self.selected = self.drag = self.pending = self.render_job = None
        self.proof_ready = self.busy = False
        self.expanded_preview = None
        self.block_level, self.block_scope = -1, None
        self.draft = None
        self.single_pick = self.region_overview = False
        self.groups, self.saved_groups = {}, {}
        self.camera = model.fitted("右前斜视")
        self.view = tk.StringVar(value="右前斜视")
        self.part = tk.StringVar(value=ALL)
        self.mirror = tk.BooleanVar()
        self.proof = tk.BooleanVar()
        self.message = tk.StringVar(value="导入素材后，单击模型放置。要限定落点，可先到「表面分区」选面板或 UV 岛。")
        self.width, self.angle, self.opacity = (tk.StringVar() for _ in range(3))
        theme(window)
        window.geometry(f"{min(1440,window.winfo_screenwidth()-40)}x{min(900,window.winfo_screenheight()-88)}")
        window.minsize(min(840, window.winfo_screenwidth()-30), min(560, window.winfo_screenheight()-76))
        window.protocol("WM_DELETE_WINDOW", self.close)
        window.bind("<Destroy>", lambda event: self.cancel_render() if event.widget is window else None, add=True)
        self.build_header()
        self.build_inspector()
        self.build_view()
        self.update_vehicle()
        self.sync()
        from studio_live_edit import LiveEditor
        try:
            self.live = LiveEditor(self, self.live_host)
        except OSError as error:
            self.live = None
            self.message.set(f"本地 Agent 连接未启动：{error}")
        localize_window(window)
        window.bind("<<StudioLanguageChanged>>", self.language_changed, add="+")

    def language_changed(self, _):
        self.layer_rows = None
        for preview in (self.preview, self.expanded_preview):
            if preview:
                preview.key = preview.layout_key = None
        self.update_vehicle()
        self.sync()

    def build_header(self):
        window = self.window
        header = title_bar(window, "涂装工作室")
        from studio_game_actions import import_skin, install_current
        self.install_button = self.button(header, "安装到游戏", lambda: install_current(self), "right", "HeaderGo.TButton")
        self.export_button = self.button(header, "烘焙导出", self.export, "right", "Header.TButton")
        self.button(header, "设置", lambda: open_settings(window), "right", "Header.TButton")
        files = ttk.Menubutton(header, text="文件", style="Header.TMenubutton")
        commands = tk.Menu(files, tearoff=False)
        for label, action in (("打开方案", self.load), ("保存方案", self.save), ("社区涂装自定义", lambda: import_skin(self))):
            commands.add_command(label=label, command=action)
        files.configure(menu=commands)
        files.pack(side="right", padx=2)
        vehicles = ttk.Menubutton(header, text="载具", style="Header.TMenubutton")
        menu = tk.Menu(vehicles, tearoff=False)
        menu.add_command(label="从游戏选车…", command=self.game_vehicle)
        menu.add_command(label="导入载具…", command=self.import_vehicle)
        vehicles.configure(menu=menu)
        vehicles.pack(side="right")
        ttk.Separator(header, orient="vertical").pack(side="left", fill="y", padx=12, pady=6)
        self.project_label = ttk.Label(header, style="HeaderMeta.TLabel", width=1)
        self.project_label.pack(side="left", fill="x", expand=True)
        self.live_host = ttk.Frame(window)
        self.live_host.pack(fill="x")
        status = ttk.Frame(window, padding=(12, 5))
        status.pack(side="bottom", fill="x")
        self.vehicle_label = ttk.Label(status, style="Accent.TLabel")
        self.vehicle_label.pack(side="right", padx=(12, 0))
        ttk.Label(status, textvariable=self.message, style="Small.TLabel").pack(side="left", fill="x", expand=True)
        ttk.Separator(window).pack(side="bottom", fill="x")

    def build_inspector(self):
        self.dock_shell = ttk.Frame(self.window)
        self.dock_shell.pack(side="right", fill="y")
        ttk.Separator(self.dock_shell, orient="vertical").pack(side="left", fill="y")
        dock = self.scrollable_dock(self.dock_shell)
        scope_box = ttk.Frame(dock)
        scope_box.pack(fill="x")
        scope_head = self.row(scope_box)
        ttk.Label(scope_head, text="编辑范围", style="Section.TLabel").pack(side="left")
        self.mesh_count = ttk.Label(scope_head, style="Small.TLabel")
        self.mesh_count.pack(side="right")
        self.parts = ttk.Combobox(scope_box, textvariable=self.part, width=30, state="readonly")
        self.parts.pack(fill="x", pady=(4, 12))
        self.parts.bind("<<ComboboxSelected>>", lambda _: self.isolate())
        bind_choice(self.parts, self.part)
        self.preview = SelectionPreview(scope_box, self.schedule)
        self.enlarge_button = ttk.Button(self.preview.heading, text="放大预览", padding=(5, 1),
                                         command=self.enlarge_selection)
        self.enlarge_button.grid(row=0, column=2, padx=(6, 0))
        self.tabs = ttk.Notebook(dock)
        self.tabs.pack(fill="both", expand=True)
        edit = ttk.Frame(self.tabs, padding=(3, 9))
        self.regions_tab = regions = ttk.Frame(self.tabs, padding=(3, 9))
        self.tabs.add(edit, text="贴花与图层")
        self.tabs.add(regions, text="表面分区")
        self.tabs.enable_traversal()
        self.section(regions, "选取模型表面")
        row = self.row(regions)
        self.panel_button = self.button(row, "选面板", lambda: self.pick_block(0), style="Pick.TButton")
        self.uv_button = self.button(row, "选 UV 岛", lambda: self.pick_block(1), style="Pick.TButton")
        self.combo_button = self.button(row, "组合选区", self.combine, style="Pick.TButton")
        ttk.Label(regions, text="面板按车体表面分块，UV 岛按贴图上的接缝分块。", style="Small.TLabel",
                  wraplength=275).pack(anchor="w", pady=4)
        ttk.Separator(regions).pack(fill="x", pady=9)
        self.section(regions, "保存分区")
        row = self.row(regions)
        ttk.Label(row, text="名称").pack(side="left", padx=(0, 6))
        self.group_name = tk.StringVar()
        self.group_entry = ttk.Entry(row, textvariable=self.group_name, width=10)
        self.group_entry.pack(side="left", fill="x", expand=True)
        self.group_entry.state(["disabled"])
        self.apply_button = self.button(row, "保存分区", self.store_region, "right")
        self.apply_button.state(["disabled"])
        self.section(regions, "分区检查")
        row = self.row(regions)
        self.button(row, "分区总览", self.show_regions)
        self.mask_button = self.button(row, "UV 蒙版", self.show_mask)
        self.mask_button.state(["disabled"])
        self.button(row, "导出分区参考图", self.export_regions)
        row = self.row(edit)
        from studio_game_actions import import_skin
        self.button(row, "社区涂装自定义", lambda: import_skin(self)).pack_configure(fill="x", expand=True)
        row = self.row(edit)
        self.add_button = self.button(row, "导入素材", self.add, style="Go.TButton")
        self.tile_button = self.button(row, "添加底纹", lambda: self.add(tile=True))
        for control in (self.add_button, self.tile_button):
            control.pack_configure(expand=True, fill="x")
        self.layers_title = self.section(edit, "图层")
        row = self.row(edit, expand=True)
        self.listbox = ttk.Treeview(row, columns=("kind",), show="tree", selectmode="browse", height=2)
        self.listbox.column("#0", width=176, minwidth=80)
        self.listbox.column("kind", width=62, minwidth=62, stretch=False, anchor="center")
        self.layer_rows, self.thumbnails = (), {}
        scroll = ttk.Scrollbar(row, command=self.listbox.yview)
        scroll.pack(side="right", fill="y")
        self.listbox.configure(yscrollcommand=scroll.set)
        self.listbox.pack(side="left", fill="both", expand=True)
        self.listbox.bind("<<TreeviewSelect>>", self.select_list)
        self.empty_layers = ttk.Label(self.listbox, text="还没有图层\n导入素材后，在模型上单击放置。",
                                      justify="center", background=FIELD, style="Small.TLabel")
        self.layer_controls = []
        row = self.row(edit)
        for label, action in [("上移", lambda: self.reorder(1)), ("下移", lambda: self.reorder(-1)),
                              ("复制", self.duplicate), ("删除", self.remove)]:
            control = self.button(row, label, action)
            control.pack_configure(fill="x", expand=True)
            self.layer_controls.append(control)
        self.up_button, self.down_button = self.layer_controls[:2]
        ttk.Checkbutton(edit, text="沿车体中线镜像", variable=self.mirror, command=self.set_mirror).pack(anchor="w", pady=4)
        self.properties = properties = ttk.Frame(edit)
        ttk.Separator(properties).pack(fill="x", pady=(7, 1))
        self.section(properties, "图层属性")
        self.target_label = ttk.Label(properties, style="Small.TLabel", wraplength=285)
        self.target_label.pack(anchor="w", pady=(1, 5))
        row = self.row(properties)
        for label, variable in (("宽度 px", self.width), ("角度 °", self.angle), ("底纹 %", self.opacity)):
            box = ttk.Frame(row)
            box.pack(side="left", padx=(0, 6))
            ttk.Label(box, text=label, style="Small.TLabel").pack(anchor="w")
            entry = ttk.Entry(box, textvariable=variable, width=7)
            entry.pack()
            self.layer_controls.append(entry)
            entry.bind("<Return>", lambda _: self.apply_values())
            if variable is self.opacity:
                self.opacity_entry = entry
        self.layer_controls.append(self.button(row, "应用", self.apply_values, "right"))
        row = self.row(properties)
        for label, action in (("回到投影视角", self.locate), ("重新放置", self.reanchor)):
            self.layer_controls.append(self.button(row, label, action))
        self.assign_button = self.button(row, "套用选区", self.assign_scope)
        ttk.Label(properties, text="Shift + 滚轮缩放贴花   ·   Ctrl + 滚轮旋转", style="Small.TLabel").pack(anchor="w", pady=(4, 0))

    def build_view(self):
        window = self.window
        self.stage_area = area = ttk.Frame(window)
        area.pack(fill="both", expand=True)
        row = ttk.Frame(area, padding=(12, 8))
        row.pack(fill="x")
        ttk.Label(row, text="三维视图", style="Section.TLabel").pack(side="left", padx=(0, 10))
        views = ttk.Combobox(row, textvariable=self.view, values=[*VIEWS, FREE], width=9, state="readonly")
        views.pack(side="left")
        views.bind("<<ComboboxSelected>>", lambda _: self.preset())
        bind_choice(views, self.view)
        self.button(row, "适配部件", self.frame)
        self.button(row, "整车", self.whole)
        self.button(row, "Agent 选部件", self.pick_for_agent)
        self.redo_button = self.button(row, "重做", lambda: self.history(True), "right")
        self.undo_button = self.button(row, "撤销", self.history, "right")
        bar = ttk.Frame(area, padding=(12, 6))
        bar.pack(side="bottom", fill="x")
        self.proof_toggle = ttk.Checkbutton(bar, text="查看导出贴图", variable=self.proof, command=self.show_proof)
        self.proof_toggle.pack(side="right")
        self.focus_button = self.button(bar, "收起面板", self.toggle_dock)
        ttk.Label(bar, text="右键环绕  ·  中键平移  ·  滚轮变焦", style="Small.TLabel").pack(side="left", padx=7)
        self.canvas = tk.Canvas(area, bg=STAGE, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.mode_plate = self.canvas.create_rectangle(0, 0, 0, 0, fill=FIELD, outline="")
        self.mode_text = self.canvas.create_text(20, 16, anchor="nw", fill=ACCENT, font=(FONT, 10, "bold"))
        self.camera_text = self.canvas.create_text(0, 0, anchor="se", fill=MUTED, font=(FONT, 9))
        self.exit_tool = ttk.Button(self.canvas, command=self.cancel)
        self.canvas.bind("<Configure>", lambda _: self.schedule())
        self.canvas.bind("<ButtonPress-1>", self.press)
        self.canvas.bind("<B1-Motion>", self.move)
        self.canvas.bind("<ButtonRelease-1>", self.release)
        for widget, button, mode in ((self.canvas, 2, "pan"), (self.canvas, 3, "orbit"),
                                     (self.preview.canvases[1], 3, "orbit")):
            widget.bind(f"<ButtonPress-{button}>", lambda event, mode=mode: self.navigate_start(event, mode))
            widget.bind(f"<B{button}-Motion>", self.navigate)
            widget.bind(f"<ButtonRelease-{button}>", self.release)
        self.canvas.bind("<MouseWheel>", self.wheel)
        window.bind("<F11>", lambda _: self.toggle_dock())
        for key, action in [("<Control-z>", self.history), ("<Control-y>", lambda: self.history(True)),
                            ("<Control-s>", self.save), ("<Delete>", self.remove), ("<Escape>", self.cancel)]:
            window.bind(key, lambda event, action=action: self.shortcut(event, action))

    @staticmethod
    def scrollable_dock(window):
        holder = ttk.Frame(window)
        holder.pack(side="right", fill="y")
        holder.rowconfigure(0, weight=1)
        canvas = tk.Canvas(holder, width=1, height=1, highlightthickness=0, takefocus=False)
        canvas.grid(row=0, column=0, sticky="ns")
        scroll = ttk.Scrollbar(holder, command=canvas.yview)

        def update_scroll(first, last):
            scroll.set(first, last)
            if float(first) > 0 or float(last) < 1:
                scroll.grid(row=0, column=1, sticky="ns")
            else:
                scroll.grid_remove()

        canvas.configure(yscrollcommand=update_scroll)
        sheet = ttk.Frame(canvas)
        canvas.create_window(0, 0, anchor="nw", window=sheet)
        dock = ttk.Frame(sheet, padding=(12, 10))
        dock.grid(sticky="nsew")
        canvas.bind("<Configure>", lambda e: sheet.rowconfigure(0, minsize=e.height))
        sheet.bind("<Configure>", lambda e: canvas.configure(width=e.width, scrollregion=(0, 0, e.width, e.height)))

        def reveal_focus(event):
            if (scroll.winfo_ismapped() and isinstance(event.widget, tk.Misc)
                    and str(event.widget).startswith(str(dock) + ".")):
                top = event.widget.winfo_rooty() - sheet.winfo_rooty()
                height = event.widget.winfo_height()
                if isinstance(event.widget, ttk.Notebook):
                    height = event.widget.nametowidget(event.widget.select()).winfo_y()
                bottom = top + height
                if top < canvas.canvasy(0):
                    canvas.yview_moveto(top / sheet.winfo_height())
                elif bottom > canvas.canvasy(canvas.winfo_height()):
                    canvas.yview_moveto((bottom - canvas.winfo_height()) / sheet.winfo_height())

        def wheel(event):
            if (scroll.winfo_ismapped() and str(event.widget).startswith(str(dock))
                    and not isinstance(event.widget, (ttk.Combobox, ttk.Treeview, ttk.Scrollbar))):
                canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")
                return "break"

        window.winfo_toplevel().bind("<FocusIn>", reveal_focus, add="+")
        window.winfo_toplevel().bind("<MouseWheel>", wheel, add="+")
        return dock

    def toggle_dock(self):
        if self.dock_shell.winfo_manager():
            self.dock_shell.pack_forget()
            self.focus_button.configure(text=tr("展开面板"))
        else:
            self.dock_shell.pack(side="right", fill="y", before=self.stage_area)
            self.focus_button.configure(text=tr("收起面板"))
        self.schedule()

    def enlarge_selection(self):
        if self.expanded_preview:
            self.expanded_preview.winfo_toplevel().lift()
            return
        dialog = tk.Toplevel(self.window)
        dialog.title(tr("选区对照"))
        dialog.transient(self.window)
        width = min(self.window.winfo_screenwidth()-60, max(760, self.window.winfo_width()-40))
        height = min(self.window.winfo_screenheight()-100, max(480, self.window.winfo_height()-80))
        dialog.geometry(f"{width}x{height}")
        host = ttk.Frame(dialog, padding=14)
        host.pack(fill="both", expand=True)
        self.expanded_preview = SelectionPreview(host, self.schedule, expanded=True)
        effect = self.expanded_preview.canvases[1]
        effect.bind("<ButtonPress-3>", lambda event: self.navigate_start(event, "orbit"))
        effect.bind("<B3-Motion>", self.navigate)
        effect.bind("<ButtonRelease-3>", self.release)
        def closed(event):
            if event.widget is dialog:
                self.expanded_preview = None
        dialog.bind("<Destroy>", closed)
        dialog.bind("<Escape>", lambda _: dialog.destroy())
        localize_window(dialog)
        self.schedule()

    @staticmethod
    def button(parent, label, action, side="left", style="TButton"):
        button = ttk.Button(parent, text=label, command=action, style=style)
        button.pack(side=side, padx=2)
        return button

    @staticmethod
    def section(parent, text):
        label = ttk.Label(parent, text=text, style="Section.TLabel")
        label.pack(anchor="w", pady=(5, 2))
        return label

    @staticmethod
    def row(parent, expand=False):
        row = ttk.Frame(parent)
        row.pack(fill="both" if expand else "x", expand=expand, pady=3)
        return row

    def shortcut(self, event, action):
        if not self.busy and (not isinstance(event.widget, ttk.Entry) or action in (self.save, self.cancel)):
            action()
            return "break"

    @property
    def scope(self):
        label = self.part.get()
        if label.startswith("组合/"):
            return self.groups[label[3:]]
        if self.block_scope is not None and self.part.get() == scope_label(self.block_scope):
            return self.block_scope
        return "" if self.part.get() == ALL else self.part.get()

    @property
    def active_group(self):
        label = self.part.get()
        return label[3:] if label.startswith("组合/") else None

    def reserved_faces(self, except_group=None):
        members = {member for name, scope in self.groups.items() if name != except_group for member in scope}
        return self.model.scoped_faces(block_union(members)) if members else np.empty(0, dtype=np.int32)

    def update_vehicle(self):
        model = self.model
        self.vehicle_label.configure(text=model.vehicle.name)
        self.mesh_count.configure(text=tr(f"{len(model.meshes)} 个网格"))
        self.parts.configure(values=[ALL, *["组合/"+name for name in self.groups],
                                     *["材质/"+part for part in model.vehicle.parts],
                                     *["网格/"+name for name in model.meshes]])
        bind_choice(self.parts, self.part)

    def label(self, scope):
        if isinstance(scope, tuple):
            for name, members in self.groups.items():
                if members == scope:
                    return "组合/"+name
        return scope_label(scope)

    def layer_scope_label(self, scope):
        if isinstance(scope, list):
            scope = block_union(scope)
        label = self.label(scope)
        kind, _, name = label.partition("/")
        if kind == "网格":
            return name
        if kind in KINDS:
            _, block = self.model.blocks.keys[scope]
            mesh = name.partition("/")[2].partition(" · ")[0]
            return f"{tr(kind)} {block + 1} · {mesh}"
        return tr(label)

    @property
    def dirty(self):
        return bool(self.single_pick or self.draft or self.layers != self.saved or self.groups != self.saved_groups)

    def schedule(self):
        if self.render_job is None:
            self.render_job = self.window.after_idle(self.render)

    def cancel_render(self):
        if self.render_job:
            self.window.after_cancel(self.render_job)
            self.render_job = None

    def render(self):
        self.cancel_render()
        size = (self.canvas.winfo_width(), self.canvas.winfo_height())
        if min(size) <= 1:
            return
        scope = self.scope
        if self.block_level >= 0 and (self.draft is not None or isinstance(scope, tuple)):
            scope = ""
        elif self.block_level >= 0 and scope.startswith(("面板/", "UV岛/")):
            if self.block_level != 1 or not scope.startswith("面板/"):
                scope = "材质/" + scope.split("/", 2)[1]
        marked = tuple(sorted(self.draft)) if self.draft is not None else None
        live = getattr(self, "live", None)
        suggested = block_union(live.pending["members"]) if live and live.pending else None
        preview_scope = suggested or (self.scope if marked is None else marked)
        if self.dock_shell.winfo_manager():
            if preview_scope and not suggested:
                self.enlarge_button.grid()
            else:
                self.enlarge_button.grid_remove()
            self.preview.refresh(self.viewport, preview_scope, self.camera[:2], self.layers, self.proof.get())
        if self.expanded_preview:
            if preview_scope:
                self.expanded_preview.refresh(self.viewport, preview_scope, self.camera[:2], self.layers,
                                              self.proof.get())
            else:
                self.expanded_preview.winfo_toplevel().destroy()
        blocked = ()
        if self.block_level >= 0:
            faces = self.reserved_faces(self.active_group if self.draft is not None else None)
            if faces.size:
                blocks = self.model.blocks
                names = blocks.names[self.block_level]
                ids = np.unique(blocks.ids[faces, self.block_level])
                blocked = tuple(names[block] for block in ids if names[block] not in (self.draft or ()))
        artwork = self.block_level < 0 and not self.region_overview
        # Show proposed geometry on the vehicle before committing a new group or decal.
        image = self.viewport.render(self.camera, "" if suggested else scope, self.layers if artwork else [],
                                     size, self.proof.get() and not suggested, self.selected if artwork else None,
                                     self.block_level, suggested or marked, blocked,
                                     tuple(self.groups.values()) if self.region_overview else ())
        self.photo = ImageTk.PhotoImage(image, master=self.window)
        if self.canvas.find_withtag("model"):
            self.canvas.itemconfigure("model", image=self.photo)
        else:
            self.canvas.create_image(0, 0, image=self.photo, anchor="nw", tags="model")
            self.canvas.tag_lower("model")
        for button, active in ((self.panel_button, self.block_level == 0),
                               (self.uv_button, self.block_level == 1),
                               (self.combo_button, self.draft is not None)):
            button.state(["selected" if active else "!selected"])
        mode = "整车投影" if not self.scope else "局部投影"
        if suggested:
            mode = f"建议选区 · {len(suggested)} 块"
        elif self.proof.get():
            mode = "回读游戏贴图"
        elif self.block_level >= 0:
            mode = ("组合选区" if self.draft is not None else "选取") + " · " + KINDS[self.block_level]
            if self.draft is not None:
                mode += f" · {len(self.draft)} 块"
        elif self.region_overview:
            mode = "分区总览"
        elif self.pending:
            mode += " · 单击放置"
        if self.pending or self.block_level >= 0:
            self.exit_tool.configure(text=tr("取消放置" if self.pending else "退出选取"))
            self.exit_tool.place(relx=1, x=-12, y=10, anchor="ne")
        else:
            self.exit_tool.place_forget()
        self.add_button.configure(text=tr("保存分区并贴花" if self.draft else "导入素材"))
        self.tile_button.configure(text=tr("保存分区并加底纹" if self.draft else "添加底纹"))
        self.canvas.itemconfigure(self.mode_text, text=tr(mode))
        left, top, right, bottom = self.canvas.bbox(self.mode_text)
        self.canvas.coords(self.mode_plate, left-8, top-4, right+8, bottom+4)
        self.canvas.coords(self.camera_text, size[0]-12, size[1]-8)
        self.canvas.itemconfigure(self.camera_text, text=f"{self.camera[0]:.0f}° / {self.camera[1]:.0f}°")
        self.assign_button.state(["!disabled"] if self.selected is not None and self.block_scope else ["disabled"])
        title = self.path.name if self.path else "未命名方案"
        dirty = self.dirty
        self.project_label.configure(text=tr(f"{title} · 已修改") if dirty else (title if self.path else tr(title)))
        self.window.title(f"{'* ' if dirty else ''}{tr(title) if not self.path else title}  ·  {self.model.vehicle.name}  ·  {tr('涂装工作室')}")

    def sync(self):
        names = [Path(item["asset"]).stem for item in self.layers]
        counts = Counter(names)
        rows = []
        for item, name in zip(self.layers, names):
            if counts[name] > 1:
                name = f"{name} · {self.layer_scope_label(item.get('scope'))}"
            rows.append((item["asset"], bool(item.get("tile")), bool(item.get("mirror")), name))
        if rows != self.layer_rows:
            self.listbox.delete(*self.listbox.get_children())
            images = {}
            for index in reversed(range(len(rows))):
                asset, tile, mirrored, name = rows[index]
                if asset not in images:
                    images[asset] = self.thumbnails.get(asset) or ImageTk.PhotoImage(
                        ImageOps.pad(source(asset), (30, 24), color=(0, 0, 0, 0)), master=self.window)
                kind = "底纹" if tile else "贴花"
                self.listbox.insert("", "end", iid=str(index), text="  "+name, image=images[asset],
                                    values=(tr(("镜像" if mirrored else "") + kind),))
            self.layer_rows, self.thumbnails = rows, images
        self.layers_title.configure(text=tr(f"图层  ·  {len(rows)}"))
        if rows:
            self.empty_layers.place_forget()
        else:
            self.empty_layers.place(relx=.5, rely=.5, anchor="center")
        layer = self.layers[self.selected] if self.selected is not None else None
        if layer is not None:
            if not self.properties.winfo_manager():
                self.properties.pack(fill="x")
            row = str(self.selected)
            if self.listbox.selection() != (row,):
                self.listbox.selection_set(row)
                self.listbox.focus(row)
                self.listbox.see(row)
            self.mirror.set(layer.get("mirror", False))
        else:
            self.properties.pack_forget()
            if self.listbox.selection():
                self.listbox.selection_remove(*self.listbox.selection())
        self.target_label.configure(text=tr(f"投影到 {self.label(layer.get('scope'))}   ·   {layer.get('view', FREE)}"
                                          if layer else "选中图层后可调整尺寸、角度和位置。"))
        for control in self.layer_controls:
            control.state(["!disabled"] if layer else ["disabled"])
        if layer:
            if self.selected == len(rows)-1:
                self.up_button.state(["disabled"])
            if self.selected == 0:
                self.down_button.state(["disabled"])
            if not layer.get("tile"):
                self.opacity_entry.state(["disabled"])
        self.width.set(layer["width"] if layer else "")
        self.angle.set(layer["angle"] if layer else "")
        self.opacity.set(round(layer.get("opacity", 1)*100) if layer and layer.get("tile") else "")
        self.export_button.state(["!disabled"] if rows or self.model.vehicle.config.get("community_base") else ["disabled"])
        self.undo_button.state(["!disabled"] if self.undo_stack else ["disabled"])
        self.redo_button.state(["!disabled"] if self.redo_stack else ["disabled"])
        self.proof_toggle.state(["!disabled"] if self.proof_ready else ["disabled"])
        self.schedule()

    def select_list(self, _):
        selected = self.listbox.selection()
        if selected and int(selected[0]) != self.selected:
            self.cancel()
            self.selected = int(selected[0])
            self.sync()

    def remember(self, *, live=False):
        entry = (copy.deepcopy(self.layers), self.selected, self.groups.copy(), self.block_scope, self.part.get())
        self.undo_stack.append((*entry, self.live.edit_context()) if live else entry)
        del self.undo_stack[:-60]
        self.redo_stack.clear()

    def changed(self):
        if getattr(self, "live", None):
            self.live.version += 1
        self.preview.key = None
        if self.expanded_preview:
            self.expanded_preview.key = None
        self.proof.set(False)
        if self.proof_ready:
            self.viewport.set_proofs()
        self.proof_ready = False
        self.sync()

    def history(self, redo=False):
        origin, destination = (self.redo_stack, self.undo_stack) if redo else (self.undo_stack, self.redo_stack)
        context = self.live.edit_context() if origin and len(origin[-1]) == 6 else None
        self.cancel()
        if origin:
            entry = (self.layers, self.selected, self.groups, self.block_scope, self.part.get())
            destination.append((*entry, context) if context is not None else entry)
            previous = origin.pop()
            self.layers, self.selected, self.groups, self.block_scope, label = previous[:5]
            self.part.set(label)
            self.mask_button.state(["!disabled"] if self.block_scope else ["disabled"])
            self.update_vehicle()
            if context is not None:
                self.live.restore_context(previous[5])
            self.changed()

    def cancel(self):
        if self.pending:
            self.message.set("已取消放置。")
        self.pending = self.drag = None
        self.draft = None
        self.schedule()
        self.single_pick = self.region_overview = False
        self.group_name.set("")
        self.apply_button.state(["disabled"])
        self.group_entry.state(["disabled"])
        if self.block_level >= 0:
            self.block_level = -1
            self.message.set("已退出分块选择。")
            self.schedule()
        self.canvas.configure(cursor="")

    def pick_block(self, level):
        if self.draft is None:
            self.cancel()
        self.block_level = level
        self.proof.set(False)
        self.canvas.focus_set()
        self.canvas.configure(cursor="crosshair")
        if self.draft is None:
            self.message.set(f"单击彩色表面选择{KINDS[level]}，灰色不可选。右键环绕，Esc 取消。")
        else:
            self.message.set(f"点选{KINDS[level]}加入或移除，灰色不可选。已选 {len(self.draft)} 块。")
        self.schedule()

    def pick_for_agent(self):
        self.tabs.select(self.regions_tab)
        self.pick_block(0)
        self.message.set("在车模上单击要讨论的面板，再请 Agent 分析当前选区。")

    def combine(self):
        if self.draft is not None:
            self.cancel()
            return
        self.cancel()
        scope = self.block_scope
        self.draft = set(scope if isinstance(scope, tuple) else [scope] if scope else [])
        if self.draft and self.active_group is None:
            reserved = self.reserved_faces()
            self.draft = {member for member in self.draft
                          if not np.intersect1d(self.model.scoped_faces(member), reserved, assume_unique=True).size}
        self.group_entry.state(["!disabled"])
        self.group_name.set(self.active_group or "")
        if scope:
            self.camera = self.model.fitted(self.view.get() if self.view.get() in VIEWS else "右前斜视")
        self.pick_block(0)
        if self.draft:
            self.apply_button.state(["!disabled"])

    def apply_combo(self):
        members = self.draft if self.draft is not None else [self.block_scope] if self.single_pick else []
        if members:
            scope = block_union(members)
            name = self.group_name.get().strip()
            if not name:
                number = 1
                while f"选区 {number}" in self.groups:
                    number += 1
                name = f"选区 {number}"
            old = self.groups.get(name)
            if old is not None and name != self.active_group:
                self.message.set("该名称已有选区，请更换名称，或从部件列表选中原组合再编辑。")
                return
            added = self.model.scoped_faces(scope)
            if old is not None:
                added = np.setdiff1d(added, self.model.scoped_faces(old), assume_unique=True)
            if np.intersect1d(added, self.reserved_faces(name), assume_unique=True).size:
                self.message.set("包含其他组合已占用的区域，请移除重叠块或按原名称编辑。")
                return
            self.remember()
            if old is not None and old != scope:
                for layer in self.layers:
                    if layer.get("scope") == old:
                        layer["scope"] = scope
                        if layer.get("mirror") and self.model.opposite(scope) is None:
                            layer["mirror"] = False
            self.groups[name] = scope
            self.update_vehicle()
            self.isolate_block(scope)
            self.changed()
            return True
        return False

    def store_region(self):
        if self.apply_combo():
            self.show_regions()

    def show_regions(self):
        if (self.draft or self.single_pick) and not self.apply_combo():
            return
        if not self.groups:
            self.message.set("先选取一个面板或 UV 岛，再查看分区。")
            return
        self.whole()
        self.proof.set(False)
        self.region_overview = True
        self.message.set(f"整车共 {len(self.groups)} 个分区。白色为未分区表面，点击色块可编辑，右键可环绕。")
        self.schedule()

    def export_regions(self):
        if not (self.groups or self.draft or self.single_pick):
            self.message.set("先选取一个面板或 UV 岛，再导出分区参考图。")
            return
        path = filedialog.asksaveasfilename(parent=self.window, defaultextension=".png", initialdir=ROOT/"preview",
                                            initialfile=f"{self.model.vehicle.name}_分区参考图.png",
                                            filetypes=[(tr("分区参考图"), "*.png")])
        if path:
            try:
                if (self.draft or self.single_pick) and not self.apply_combo():
                    return
                self.region_sheet().save(path, "PNG")
                self.message.set(f"分区参考图已导出到 {path}")
            except ERRORS as error:
                messagebox.showerror(tr("参考图导出失败"), str(error), parent=self.window)
            finally:
                self.schedule()

    def region_sheet(self):
        font = ImageFont.truetype("msyh.ttc", 20)
        title_font = ImageFont.truetype("msyh.ttc", 32)
        regions = tuple(self.groups.values())
        names = [*self.groups, "未分区"]
        width = max(1440, 100 + int(max(map(font.getlength, names))))
        legend = []
        xpos, ypos = 32, 0
        for index, name in enumerate(names):
            item_width = 58 + int(font.getlength(name))
            if xpos + item_width > width - 16:
                xpos, ypos = 32, ypos + 34
            legend.append((xpos, ypos, name, region_color(index) if index < len(regions) else "#eef0ed"))
            xpos += item_width
        top = 116 + ypos
        views = ("右前斜视", "左后斜视", "右侧", "左侧", "车顶", "车尾")
        card_width, card_height = width // 2 - 32, 378
        sheet = Image.new("RGB", (width, top + 3 * card_height + 16), "#182126")
        draw = ImageDraw.Draw(sheet)
        draw.text((32, 12), f"{self.model.vehicle.name}   /   分区设计参考", font=title_font, fill="#f0f3ef")
        for xpos, ypos, name, color in legend:
            draw.rectangle((xpos, 72+ypos, xpos+19, 91+ypos), fill=color)
            draw.text((xpos+28, 68+ypos), name, font=font, fill="#e6eae7")
        for index, view in enumerate(views):
            xpos, ypos = 24 + (index % 2) * (width // 2), top + (index // 2) * card_height
            size = (card_width, card_height - 12)
            image = self.viewport.render(self.model.fitted(view), "", [], (size[0]*2, size[1]*2), regions=regions)
            sheet.paste(image.resize(size, Image.Resampling.LANCZOS), (xpos, ypos))
            draw.text((xpos+12, ypos+6), view, font=font, fill="#d7e2db")
        return sheet

    def assign_scope(self):
        if self.selected is None or not self.block_scope:
            self.message.set("先选定一个范围，再从图层列表选择要套用的元素。")
            return
        layer = self.layers[self.selected]
        self.remember()
        layer["scope"] = self.block_scope
        if layer.get("mirror") and self.model.opposite(self.block_scope) is None:
            layer["mirror"] = False
        self.changed()
        self.message.set("已按所选范围裁切图层。")

    def select_block(self, face):
        scope = self.model.blocks.at(face, KINDS[self.block_level])
        if self.draft is not None:
            self.draft.symmetric_difference_update((scope,))
            self.apply_button.state(["!disabled"] if self.draft else ["disabled"])
            self.message.set(f"已选 {len(self.draft)} 块。可切换面板／UV 岛，或点「保存分区」。")
            self.schedule()
            return
        self.isolate_block(scope)
        self.single_pick = True
        self.group_entry.state(["!disabled"])
        self.apply_button.state(["!disabled"])
        self.message.set("可输入名称并点「保存分区」，或直接按 Ctrl+S 保存方案。")
        self.sync()

    def isolate_block(self, scope):
        self.cancel()
        self.selected = None
        self.part.set(self.label(scope))
        self.block_scope = scope
        self.mask_button.state(["!disabled"])
        self.camera = self.model.fit_camera(*self.camera[:2], scope)
        self.message.set("已隔离所选分块。可放置素材、查看 UV 蒙版，或点「整车」回看。")
        self.sync()

    def show_mask(self):
        scope = self.block_scope
        if not scope:
            return
        model = self.model
        masks = model.block_masks(scope)
        face_ids = model.scoped_faces(scope)
        count = len(np.unique(model.blocks.ids[face_ids, 1]))
        dialog = tk.Toplevel(self.window)
        dialog.title("分块 UV 蒙版")
        dialog.transient(self.window)
        part_choice = tk.StringVar(value=next(iter(masks)))
        if len(masks) > 1:
            chooser = ttk.Combobox(dialog, values=tuple(masks), textvariable=part_choice, state="readonly")
            chooser.pack(fill="x", padx=8, pady=5)
        description = ttk.Label(dialog, padding=(10, 7))
        description.pack()
        image = ttk.Label(dialog)
        image.pack()
        info = ttk.Label(dialog, padding=(8, 5))
        info.pack()
        def update(*_):
            part = part_choice.get()
            mask = masks[part]
            filename = next(name for name in model.vehicle.files if Path(name).stem == part)
            with Image.open(model.vehicle.template/filename) as original:
                base = original.convert("RGB")
            marked = Image.blend(base, Image.new("RGB", base.size, "#ffba44"), .80)
            guide = Image.composite(marked, base.point(lambda value: int(value*.36)), mask)
            side = min(510, max(180, self.window.winfo_screenheight()-235))
            guide.thumbnail((side, side), Image.Resampling.LANCZOS)
            image.image = ImageTk.PhotoImage(guide, master=dialog)
            image.configure(image=image.image)
            box = mask.getbbox()
            info.configure(text=tr(f"像素范围 {box}  ·  金色为可写区域"))
            description.configure(text=tr(f"{filename} · {mask.width} × {mask.height} px · 全选区 {len(face_ids)} 面 / {count} 岛"))
        part_choice.trace_add("write", update)
        update()
        ttk.Label(dialog, text=("组合蒙版已排除与未选面共用的纹素。" if isinstance(scope, tuple)
                                else "共用相同 UV 的表面会一起显色。")).pack()
        row = self.row(dialog)

        def save():
            part = part_choice.get()
            mask = masks[part]
            token = "组合" if isinstance(scope, tuple) else scope.rsplit(" · ", 1)[-1]
            path = filedialog.asksaveasfilename(parent=dialog, initialdir=ROOT/"preview",
                                                initialfile=f"{part}_{token}.png", defaultextension=".png",
                                                filetypes=[(tr("原尺寸灰度蒙版"), "*.png")])
            if path:
                try:
                    mask.save(path, format="PNG")
                    self.message.set(f"已导出原尺寸分块蒙版：{path}")
                except OSError as error:
                    messagebox.showerror(tr("蒙版导出失败"), str(error), parent=dialog)

        self.button(row, "导出蒙版 PNG", save)
        self.button(row, "关闭", dialog.destroy, "right")
        localize_window(dialog)

    def preset(self):
        if self.view.get() in VIEWS:
            self.camera = self.model.fitted(self.view.get(), self.scope)
        self.schedule()

    def frame(self):
        if self.view.get() not in VIEWS:
            self.view.set("右前斜视")
        self.preset()

    def isolate(self):
        self.cancel()
        self.block_scope = self.groups.get(self.part.get()[3:]) if self.part.get().startswith("组合/") else None
        self.mask_button.state(["!disabled"] if self.block_scope else ["disabled"])
        self.frame()

    def whole(self):
        self.part.set(ALL)
        self.isolate()

    def navigate_start(self, event, mode):
        self.drag = (mode, event.x, event.y, self.camera)
        self.canvas.configure(cursor="fleur")

    def navigate(self, event):
        if not self.drag or self.drag[0] not in ("pan", "orbit"):
            return
        mode, xpos, ypos, camera = self.drag
        yaw, pitch, *center, scale = camera
        dx, dy = event.x-xpos, event.y-ypos
        if mode == "orbit":
            yaw, pitch = (yaw-dx*.36+180) % 360-180, np.clip(pitch+dy*.36, -90, 90)
        else:
            fit = min(self.canvas.winfo_width()/CANVAS[0], self.canvas.winfo_height()/CANVAS[1])
            center = center - np.array([dx, dy, 0]) @ camera_axes(yaw, pitch) / (scale*fit)
        self.camera = (yaw, pitch, *center, scale)
        self.view.set(FREE)
        self.schedule()

    def release(self, _):
        self.drag = None
        self.canvas.configure(cursor="crosshair" if self.pending or self.block_level >= 0 else "")

    def wheel(self, event):
        factor = 1.12 if event.delta > 0 else 1/1.12
        if event.state & 4:
            if self.selected is not None:
                self.angle.set(self.layers[self.selected]["angle"] + (5 if event.delta > 0 else -5))
                self.apply_values()
        elif event.state & 1:
            if self.selected is not None:
                layer = self.layers[self.selected]
                self.width.set(np.clip(round(layer["width"]*factor), 1, 3200))
                self.apply_values()
        else:
            base = self.model.fitted("右前斜视", self.scope)[-1]
            self.camera = (*self.camera[:-1], np.clip(self.camera[-1]*factor, base/12, base*50))
            self.view.set(FREE)
            self.schedule()

    def add(self, tile=False):
        path = filedialog.askopenfilename(parent=self.window, initialdir=ROOT/"assets",
                                          filetypes=[(tr("图像素材"), "*.png *.webp *.jpg *.jpeg *.tga *.bmp")])
        if not path:
            return
        try:
            asset = reference(path)
            source(asset)
        except ERRORS as error:
            messagebox.showerror(tr("素材读取失败"), str(error))
            return
        if self.draft and not self.apply_combo():
            self.tabs.select(self.regions_tab)
            return
        layer = dict(asset=asset, width=200, angle=0, x=0, y=0, mirror=self.mirror.get())
        if tile:
            layer.update(tile=True, width=min(source(asset).width, 3200), opacity=.35)
        self.arm(layer)

    def arm(self, layer, replacing=None):
        self.cancel()
        self.pending = (layer, replacing)
        self.drag = None
        self.proof.set(False)
        self.canvas.configure(cursor="crosshair")
        self.message.set("单击可涂表面放置素材，Esc 取消。")
        self.schedule()

    def reanchor(self):
        if self.selected is not None:
            self.arm(copy.deepcopy(self.layers[self.selected]), self.selected)

    def press(self, event):
        self.canvas.focus_set()
        if self.render_job:
            self.render()
        hit = self.viewport.pick(event.x, event.y)
        if self.block_level >= 0:
            if hit is not None:
                self.select_block(hit[1])
            return
        if self.region_overview:
            if hit is not None:
                for region in reversed(self.groups.values()):
                    if self.model.scope_contains(region, hit[1]):
                        self.isolate_block(region)
                        break
            return
        if self.pending:
            if hit is None:
                self.message.set("此处没有可涂表面，请点选白模或切换编辑部件。")
                return
            layer, replacing = self.pending
            world = np.append(hit[0], 1)
            point = self.model.matrix(self.camera) @ world
            layer.update(view=self.view.get(), camera=list(self.camera), scope=self.scope,
                         x=round(point[0]), y=round(point[1]), mirror=self.mirror.get())
            if layer["mirror"] and self.model.opposite(self.scope) is None:
                layer["mirror"] = False
            self.remember()
            if replacing is None:
                self.layers.append(layer)
                self.selected = len(self.layers)-1
            else:
                self.layers[replacing] = layer
                self.selected = replacing
            self.cancel()
            self.message.set("该块没有唯一的镜像对应，已单侧放置。" if self.mirror.get() and not layer["mirror"]
                             else "素材已放置。可拖动贴花，或在图层属性中输入角度和宽度。")
            self.changed()
        elif hit is not None and hit[2] and not self.proof.get():
            position, _, number = hit
            self.selected = abs(number)-1
            layer = self.layers[self.selected]
            matrix = self.model.matrix(layer_camera(layer), number < 0)
            offset = np.array([layer["x"], layer["y"]]) - (matrix @ np.append(position, 1))[:2]
            self.drag = ("layer", matrix, offset, False)
            self.sync()

    def move(self, event):
        if not self.drag or self.drag[0] != "layer":
            return
        hit = self.viewport.pick(event.x, event.y)
        if hit is None:
            return
        _, matrix, offset, started = self.drag
        layer = self.layers[self.selected]
        face = hit[1]
        scope = layer.get("scope", "")
        if not self.model.scope_contains(scope, face):
            if not layer.get("mirror") or not self.model.scope_contains(self.model.opposite(scope), face):
                return
        point = (matrix @ np.append(hit[0], 1))[:2]+offset
        xpos, ypos = map(round, point)
        if (xpos, ypos) != (layer["x"], layer["y"]):
            if not started:
                self.remember()
                self.drag = ("layer", matrix, offset, True)
            layer.update(x=xpos, y=ypos)
            self.changed()

    def apply_values(self):
        if self.selected is None:
            return
        layer = self.layers[self.selected]
        try:
            width, angle = int(self.width.get()), float(self.angle.get())
            limit = max(3200, source(layer["asset"]).width) if layer.get("tile") else 3200
            if not 1 <= width <= limit or not np.isfinite(angle):
                raise ValueError()
            values = dict(width=width, angle=angle % 360)
            if layer.get("tile"):
                opacity = float(self.opacity.get())/100
                if not 0 < opacity <= 1:
                    raise ValueError()
                values["opacity"] = opacity
        except ValueError:
            self.message.set("宽度范围 1–3200 px，角度为有限数值，底纹透明度范围 1–100%。")
            return
        if any(layer.get(key) != value for key, value in values.items()):
            self.remember()
            layer.update(values)
            self.changed()

    def set_mirror(self):
        if self.selected is not None and self.pending is None:
            if self.mirror.get() and self.model.opposite(self.layers[self.selected].get("scope", "")) is None:
                self.mirror.set(False)
                self.message.set("组合内需要同时包含配对的左右分块。" if isinstance(self.layers[self.selected].get("scope"), tuple)
                                 else "该块没有唯一的镜像对应，可在另一侧单独选块。")
                return
            self.remember()
            self.layers[self.selected]["mirror"] = self.mirror.get()
            self.changed()

    def locate(self):
        if self.selected is not None:
            self.cancel()
            layer = self.layers[self.selected]
            scope = layer.get("scope", "")
            self.part.set(self.label(scope))
            self.block_scope = scope if isinstance(scope, tuple) or scope.startswith(("面板/", "UV岛/")) else None
            self.mask_button.state(["!disabled"] if self.block_scope else ["disabled"])
            self.view.set(layer.get("view", FREE))
            camera = layer_camera(layer)
            self.camera = self.model.fitted(camera) if isinstance(camera, str) else camera
            self.schedule()

    def reorder(self, direction):
        if self.selected is not None and 0 <= self.selected+direction < len(self.layers):
            self.cancel()
            self.remember()
            layer = self.layers.pop(self.selected)
            self.selected += direction
            self.layers.insert(self.selected, layer)
            self.changed()

    def duplicate(self):
        if self.selected is not None:
            self.cancel()
            self.remember()
            self.layers.insert(self.selected+1, copy.deepcopy(self.layers[self.selected]))
            self.selected += 1
            self.changed()

    def remove(self):
        if self.selected is not None:
            self.cancel()
            self.remember()
            del self.layers[self.selected]
            self.selected = min(self.selected, len(self.layers)-1) if self.layers else None
            self.changed()

    def save(self):
        path = filedialog.asksaveasfilename(parent=self.window, defaultextension=".json",
                                            initialdir=self.path.parent if self.path else ROOT/"preview/projection",
                                            initialfile=self.path.name if self.path else "涂装方案.json",
                                            filetypes=[(tr("涂装方案"), "*.json")])
        if not path:
            return False
        try:
            if (self.draft or self.single_pick) and not self.apply_combo():
                return False
            write_plan(path, self.layers, self.model.vehicle, self.groups, self.active_group)
        except ERRORS as error:
            messagebox.showerror(tr("保存失败"), str(error))
            return False
        self.saved, self.path = copy.deepcopy(self.layers), Path(path)
        self.saved_groups = self.groups.copy()
        self.sync()
        self.message.set(f"已保存到 {path}")
        return True

    def may_replace(self):
        if not self.dirty:
            return True
        answer = messagebox.askyesnocancel(tr("当前方案已修改"), tr("保存当前方案后继续？"))
        return answer is not None and (not answer or self.save())

    def replace_project(self, vehicle, layers, path=None, groups=None, active_group=None):
        model = self.model if self.model.vehicle.config == vehicle.config else Model(vehicle)
        for layer in layers:
            model.scoped_faces(layer.get("scope", ""))
        for scope in (groups or {}).values():
            model.scoped_faces(scope)
        if not self.may_replace():
            return False
        if model is not self.model:
            self.viewport = Viewport(model, self.viewport.ctx)
            self.model = model
        self.cancel()
        self.layers, self.saved, self.path = layers, copy.deepcopy(layers), path
        self.groups = dict(groups or {})
        self.saved_groups = self.groups.copy()
        self.selected = len(layers)-1 if layers else None
        self.undo_stack.clear()
        self.redo_stack.clear()
        self.block_scope = None
        self.mask_button.state(["disabled"])
        self.part.set(ALL)
        self.view.set("右前斜视")
        self.frame()
        self.update_vehicle()
        self.changed()
        if active_group:
            self.isolate_block(self.groups[active_group])
        elif layers:
            self.locate()
        elif self.groups:
            self.show_regions()
        self.message.set(f"已载入 {vehicle.name}，共 {len(self.groups)} 个分区、{len(layers)} 个图层。")
        return True

    def load(self):
        path = filedialog.askopenfilename(parent=self.window, initialdir=ROOT/"preview/projection",
                                          filetypes=[(tr("涂装方案"), "*.json")])
        if path:
            try:
                data = read_project(path)
                self.replace_project(Vehicle(data.get("vehicle", self.model.vehicle.config)), data["layers"], Path(path),
                                     data.get("groups"), data.get("active_group"))
            except ERRORS as error:
                messagebox.showerror(tr("方案读取失败"), str(error))

    def game_vehicle(self):
        from white_model_dialog import open_dialog
        open_dialog(self.window, lambda config: self.replace_project(Vehicle(config), []))

    def import_vehicle(self):
        path = filedialog.askopenfilename(parent=self.window, initialdir=ROOT/"vehicles",
                                          filetypes=[(tr("载具配置或白模"), "*.json *.obj *.glb")])
        if not path:
            return
        try:
            path = Path(path)
            if path.suffix.lower() == ".json":
                vehicle = Vehicle(path)
            else:
                manifest = filedialog.askopenfilename(parent=self.window, title=tr("选择该载具官方 TGA 目录中的 .blk"),
                                                      initialdir=ROOT, filetypes=[(tr("游戏涂装清单"), "*.blk")])
                if not manifest:
                    return
                vehicle = Vehicle(dict(name=path.stem, model=reference(path), blk=reference(manifest),
                                       template=reference(Path(manifest).parent)))
            self.replace_project(vehicle, [])
        except ERRORS as error:
            messagebox.showerror(tr("载具读取失败"), str(error))

    def show_proof(self):
        self.cancel()
        self.schedule()

    def export(self):
        if self.busy or not (self.layers or self.model.vehicle.config.get("community_base")):
            self.message.set("请先放置素材。")
            return
        model, layers = self.model, copy.deepcopy(self.layers)
        groups = self.groups.copy()
        active = self.active_group
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        destination = ROOT/"export"/f"{model.vehicle.blk.stem}_{stamp}"
        replies = queue.Queue()
        self.busy = True
        dialog = tk.Toplevel(self.window)
        dialog.title("烘焙导出")
        dialog.transient(self.window)
        dialog.protocol("WM_DELETE_WINDOW", lambda: None)
        dialog.grab_set()
        ttk.Label(dialog, text="正在烘焙 UV 并回读游戏贴图…", padding=20).pack()
        progress = ttk.Progressbar(dialog, mode="indeterminate")
        progress.pack(fill="x", padx=20, pady=(0, 16))
        localize_window(dialog)
        progress.start()

        def worker():
            try:
                replies.put(export_project(model, layers, destination, groups, active))
            except Exception as error:
                replies.put(error)

        def finish():
            try:
                result = replies.get_nowait()
            except queue.Empty:
                self.window.after(100, finish)
                return
            self.busy = False
            progress.stop()
            dialog.destroy()
            if isinstance(result, Exception):
                messagebox.showerror(tr("导出失败"), str(result))
                return
            self.viewport.set_proofs(result)
            self.proof_ready = True
            self.proof.set(True)
            self.whole()
            self.sync()
            self.message.set(f"已导出到 {destination.name}。当前显示回读的游戏贴图。")
            if messagebox.askyesno(tr("导出完成"), f"{destination}\n\n" + tr("打开导出目录？")):
                os.startfile(destination)

        threading.Thread(target=worker, daemon=True).start()
        self.window.after(100, finish)

    def close(self):
        if not self.busy and self.may_replace():
            self.window.destroy()
