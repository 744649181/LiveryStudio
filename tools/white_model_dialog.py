"""Pick a vehicle from the installed game and open it in the livery studio."""
import json
import os
import queue
import subprocess
import tempfile
import threading
import tkinter as tk
from collections import deque
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from extract_white_model import ROOT, backend_command, detect_game, is_game, normalized
from studio_i18n import english
from studio_preferences import get_language, localize_window, save_settings, tr
from studio_theme import FIELD, theme, title_bar


OUTPUT = ROOT / "export" / "white_models"
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class VehiclePicker:
    def __init__(self, window, open_vehicle=None):
        self.window, self.open_vehicle = window, open_vehicle
        self.catalog = {}
        self.search_index = {}
        self.process = self.timer = None
        theme(window)
        window.title("从游戏选车涂装")
        window.minsize(670, 460)
        title_bar(window, "载具浏览器", "War Thunder")
        panel = ttk.Frame(window, padding=(20, 16))
        panel.pack(fill="both", expand=True)
        panel.columnconfigure(1, weight=1)
        panel.rowconfigure(5, weight=1)
        self.game = tk.StringVar(window, value=str(detect_game() or ""))
        self.query = tk.StringVar(window)
        self.status = tk.StringVar(window)
        ttk.Label(panel, text="游戏安装目录", style="Section.TLabel").grid(row=0, column=0, columnspan=4, sticky="w")
        self.folder = ttk.Entry(panel, textvariable=self.game, width=40)
        self.folder.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(5, 8))
        self.folder.bind("<Return>", lambda _: self.scan())
        self.browse = ttk.Button(panel, text="浏览…", command=self.choose_folder)
        self.browse.grid(row=1, column=2, padx=6)
        self.refresh = ttk.Button(panel, text="扫描载具", command=self.scan)
        self.refresh.grid(row=1, column=3)
        ttk.Separator(panel).grid(row=2, column=0, columnspan=4, sticky="ew", pady=(5, 12))
        ttk.Label(panel, text="搜索名称、类型或游戏 ID", style="Section.TLabel").grid(
            row=3, column=0, columnspan=2, sticky="w")
        self.count = ttk.Label(panel, style="Small.TLabel")
        self.count.grid(row=3, column=2, columnspan=2, sticky="e")
        self.keyword = ttk.Entry(panel, textvariable=self.query)
        self.keyword.grid(row=4, column=0, columnspan=3, sticky="ew", padx=(0, 6), pady=(5, 9))
        self.keyword.bind("<Down>", self.focus_results)
        self.clear = ttk.Button(panel, text="清除搜索", command=self.clear_search)
        self.clear.grid(row=4, column=3, sticky="ew", pady=(5, 9))
        table = ttk.Frame(panel)
        table.grid(row=5, column=0, columnspan=4, sticky="nsew")
        self.items = ttk.Treeview(table, columns=("name", "type", "id"), show="headings",
                                  selectmode="browse", height=12)
        for key, label, width in (("name", "载具名称", 240), ("type", "类型", 75), ("id", "游戏 ID", 225)):
            self.items.heading(key, text=label, anchor="w")
            self.items.column(key, width=width, minwidth=60, stretch=key != "type")
        scroll = ttk.Scrollbar(table, command=self.items.yview)
        scroll.pack(side="right", fill="y")
        self.items.pack(fill="both", expand=True)
        self.items.configure(yscrollcommand=scroll.set)
        self.items.bind("<<TreeviewSelect>>", lambda _: self.update_buttons())
        self.items.bind("<Double-Button-1>", lambda event: self.prepare() if self.items.identify_row(event.y) else None)
        self.items.bind("<Return>", lambda _: self.prepare())
        self.empty = ttk.Label(self.items, padding=(12, 7), background=FIELD, style="Small.TLabel")
        ttk.Label(panel, textvariable=self.status, style="Small.TLabel", wraplength=610).grid(
            row=6, column=0, columnspan=4, sticky="w", pady=(8, 0))
        bar = ttk.Frame(panel)
        bar.grid(row=7, column=0, columnspan=4, sticky="ew", pady=(8, 0))
        if open_vehicle:
            ttk.Button(bar, text="返回", command=window.destroy).pack(side="left")
            window.bind("<Escape>", lambda _: window.destroy())
        self.start = ttk.Button(bar, text="开始涂装", command=self.prepare, style="Go.TButton")
        self.start.pack(side="right")
        self.save = ttk.Button(bar, text="导出白模 GLB…", command=self.export)
        self.save.pack(side="right", padx=8)
        self.query.trace_add("write", lambda *_: self.filter_items())
        self.game.trace_add("write", lambda *_: self.reset_catalog())
        window.bind("<Destroy>", self.on_destroy, add=True)
        self.update_buttons()
        self.keyword.focus_set()
        localize_window(window)
        window.bind("<<StudioLanguageChanged>>", lambda _: self.refresh_rows(), add="+")
        self.timer = window.after_idle(self.scan)

    def selected(self):
        ids = self.items.selection()
        return self.catalog.get(ids[0]) if ids else None

    def clear_search(self):
        self.query.set("")
        self.keyword.focus_set()

    def focus_results(self, _):
        if self.items.selection():
            self.items.focus_set()
            return "break"

    def update_buttons(self):
        for control in (self.folder, self.browse, self.refresh):
            control.state(["disabled" if self.process else "!disabled"])
        self.keyword.state(["!disabled" if self.catalog and not self.process else "disabled"])
        self.clear.state(["!disabled" if self.catalog and self.query.get() and not self.process else "disabled"])
        available = self.selected() and not self.process
        for control in (self.start, self.save):
            control.state(["!disabled" if available else "disabled"])

    def reset_catalog(self):
        self.items.delete(*self.catalog)
        self.catalog.clear()
        self.search_index.clear()
        self.empty.place_forget()
        self.count.configure(text="")
        self.update_buttons()
        self.status.set("选择游戏目录后扫描。")

    def filter_items(self):
        previous = self.items.selection()
        terms = [normalized(term) for term in self.query.get().split()]
        if terms:
            visible = [key for key, words in self.search_index.items() if all(term in words for term in terms)]
        else:
            visible = list(self.catalog)
        self.items.set_children("", *visible)
        if visible:
            current = previous[0] if previous and previous[0] in visible else visible[0]
            self.items.selection_set(current)
            self.items.focus(current)
            self.items.see(current)
            self.empty.place_forget()
        else:
            self.items.selection_remove(*previous)
            self.empty.configure(text=tr("没有匹配的载具，换个关键词或清除搜索。" if self.catalog else "此目录中没有可涂装的载具。"))
            self.empty.place(relx=.5, rely=.5, anchor="center")
        self.update_buttons()
        self.count.configure(text=tr(f"匹配 {len(visible)} / {len(self.catalog)} 辆" if terms else f"共 {len(self.catalog)} 辆"))
        self.status.set("双击载具，或在列表中按 Enter 开始涂装。" if visible else
                        "" if self.catalog else "检查游戏目录后重新扫描。")

    def choose_folder(self):
        folder = filedialog.askdirectory(parent=self.window, title=tr("选择 War Thunder 安装目录"),
                                         initialdir=self.game.get() or None)
        if folder:
            self.game.set(folder)
            self.scan()

    def scan(self):
        if self.process:
            return
        self.reset_catalog()
        if not self.game.get().strip():
            self.status.set("未找到 War Thunder 安装目录，请点「浏览…」选择。")
            return
        self.run(["--catalog"], "正在扫描游戏载具…", self.show_catalog)

    def show_catalog(self, output):
        rows = json.loads(output)
        self.reset_catalog()
        self.catalog = {row["id"]: row for row in rows}
        for unit, row in self.catalog.items():
            self.search_index[unit] = normalized(" ".join((row["name"], row.get("name_en", ""), row["type"],
                                                           english(row["type"]), unit, row["model"])))
            self.items.insert("", "end", iid=unit)
        # Only remember the folder after the scan succeeded. Keep auto-detection automatic.
        chosen = Path(self.game.get().strip())
        if is_game(chosen) and chosen.resolve() != detect_game():
            save_settings(game_path=chosen)
        self.refresh_rows()

    def refresh_rows(self):
        for unit, row in self.catalog.items():
            name = (row.get("name_en") or row["name"]) if get_language() == "en" else row["name"]
            self.items.item(unit, values=(name, tr(row["type"]), unit))
        self.filter_items()

    def prepare(self):
        row = self.selected()
        if row and not self.process:
            self.run(["--prepare", row["id"]], f"正在准备 {row['name']}…", self.enter_studio)

    def enter_studio(self, output):
        config = Path(output.strip())
        if not config.is_absolute() or not config.is_file():
            raise ValueError(f"载具配置文件缺失：{config}")
        if self.open_vehicle:
            if not self.open_vehicle(config):
                self.status.set("已保留当前方案。")
                return
            self.window.destroy()
        else:
            from skin_studio import open_editor
            self.status.set("正在打开涂装工作室…")
            if open_editor(self.window, vehicle=config):
                self.reset_catalog()
            else:
                self.status.set("打开失败，可重新选择载具。")

    def export(self):
        row = self.selected()
        if self.process or not row:
            return
        try:
            OUTPUT.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            messagebox.showerror(tr("无法打开导出目录"), str(error), parent=self.window)
            return
        choice = filedialog.asksaveasfilename(
            parent=self.window, title=tr("保存到新的 GLB 文件"), initialdir=OUTPUT,
            initialfile=f"{row['id']}_white.glb", defaultextension=".glb",
            filetypes=[(tr("白模 GLB"), "*.glb")], confirmoverwrite=False)
        if choice:
            target = Path(choice)
            if target.exists() or target.suffix.lower() != ".glb":
                messagebox.showerror(tr("请选择新的 GLB 文件"), str(target), parent=self.window)
                return
            self.run(["--model", row["id"], "--out", str(target)], "正在导出白模…",
                     lambda _: self.status.set(f"已导出到 {target}"))

    def run(self, args, message, success):
        output = None
        try:
            output = tempfile.TemporaryFile()
            process = subprocess.Popen(
                [*backend_command(), "--game-dir", self.game.get().strip(), *args],
                stdin=subprocess.PIPE, stdout=output, stderr=subprocess.PIPE, encoding="utf-8", errors="replace",
                creationflags=HIDDEN, env={**os.environ, "PYTHONIOENCODING": "utf-8", "WT_WHITE_MODEL_DIALOG": "1"})
        except (OSError, ValueError) as error:
            if output:
                output.close()
            self.status.set("无法启动提取工具。")
            messagebox.showerror(tr("载具读取失败"), tr(str(error)), parent=self.window)
            return
        self.process = process
        self.update_buttons()
        self.status.set(message)
        replies = queue.Queue()

        def read_output():
            last = deque(maxlen=8)
            try:
                with output, process.stderr:
                    for line in process.stderr:
                        line = line.strip()
                        if line:
                            last.append(line)
                            replies.put(("status", line))
                    process.wait()
                    output.seek(0)
                    if process.returncode:
                        replies.put(("error", "\n".join(last) or "提取工具意外退出。"))
                    else:
                        replies.put(("ok", output.read().decode("utf-8")))
            except (OSError, UnicodeError) as error:
                replies.put(("error", str(error)))

        def poll():
            while True:
                try:
                    state, value = replies.get_nowait()
                except queue.Empty:
                    self.timer = self.window.after(100, poll)
                    return
                if state == "status":
                    self.status.set(value)
                    continue
                self.timer = self.process = None
                process.stdin.close()
                self.update_buttons()
                try:
                    if state == "error":
                        raise ValueError(value)
                    success(value)
                except Exception as error:
                    self.status.set("操作失败，可重新选择或扫描。")
                    messagebox.showerror(tr("载具读取失败"), tr(str(error)), parent=self.window)
                return

        threading.Thread(target=read_output, daemon=True).start()
        self.timer = self.window.after(100, poll)

    def on_destroy(self, event):
        if event.widget is self.window:
            if self.timer is not None:
                self.window.after_cancel(self.timer)
            if self.process is not None:
                self.process.stdin.close()


def open_dialog(parent, open_vehicle):
    existing = parent.children.get("game_vehicles")
    if existing:
        existing.deiconify()
        existing.lift()
        return existing
    window = tk.Toplevel(parent, name="game_vehicles")
    window.transient(parent)
    VehiclePicker(window, open_vehicle)
    return window


if __name__ == "__main__":
    root = tk.Tk()
    VehiclePicker(root)
    root.mainloop()
