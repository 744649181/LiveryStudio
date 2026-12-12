"""Start a vehicle or an existing paint project before loading the 3D engine."""
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk

from PIL import Image, ImageOps, ImageTk
from skin_studio import open_editor
from studio_preferences import localize_window, open_settings, tr
from studio_theme import STAGE, theme, title_bar


ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "preview/projection/明昼试验机.json"
COVER = ROOT / "assets/studio-home-hero.jpg"


class StartPage(ttk.Frame):
    def __init__(self, window):
        theme(window)
        super().__init__(window)
        self.window = window
        window.title("涂装工作室 · 启动")
        window.geometry(f"{min(1180, window.winfo_screenwidth()-40)}x{min(710, window.winfo_screenheight()-82)}")
        window.minsize(min(720, window.winfo_screenwidth()-30), min(465, window.winfo_screenheight()-72))
        self.pack(fill="both", expand=True)
        header = title_bar(self, "涂装工作室")
        ttk.Button(header, text="设置", style="Header.TButton", command=lambda: open_settings(window)).pack(side="right")
        body = ttk.Frame(self)
        body.pack(fill="both", expand=True)
        body.columnconfigure(2, weight=1)
        body.rowconfigure(0, weight=1)
        actions = ttk.Frame(body, padding=(18, 25, 18, 14))
        actions.grid(row=0, column=0, sticky="nsew")
        ttk.Label(actions, text="工作区", style="Title.TLabel").pack(anchor="w", pady=(0, 18))
        self.new_button = ttk.Button(actions, text="新建 PLZ-05 方案", style="Go.TButton",
                                     command=lambda: self.open(vehicle="plz05"), width=18)
        self.new_button.pack(fill="x", ipady=2)
        self.open_button = ttk.Button(actions, text="打开已有方案…", command=self.choose_project)
        self.open_button.pack(fill="x", pady=(6, 0), ipady=2)
        ttk.Button(actions, text="从游戏选车…", command=self.choose_vehicle).pack(fill="x", pady=(6, 0), ipady=2)
        community = ttk.Menubutton(actions, text="社区涂装自定义")
        menu = tk.Menu(community, tearoff=False)
        menu.add_command(label="PLZ-05", command=lambda: self.open(vehicle="plz05", community=True))
        menu.add_command(label="从游戏选车…", command=lambda: self.choose_vehicle(community=True))
        community.configure(menu=menu)
        community.pack(fill="x", pady=(6, 0), ipady=2)
        ttk.Label(actions, text="选择载具后，打开下载的 ZIP 或 BLK。", style="Small.TLabel",
                  wraplength=180).pack(anchor="w", pady=(8, 0))
        self.status = tk.StringVar(window)
        ttk.Label(actions, textvariable=self.status, style="Small.TLabel", wraplength=175).pack(anchor="w", pady=(8, 0))
        ttk.Button(actions, text="安全说明", command=lambda: open_settings(window)).pack(anchor="w", side="bottom")
        ttk.Separator(body, orient="vertical").grid(row=0, column=1, sticky="ns")

        feature = ttk.Frame(body, style="Stage.TFrame")
        feature.grid(row=0, column=2, sticky="nsew")
        caption = ttk.Frame(feature, padding=(22, 14))
        caption.pack(side="bottom", fill="x")
        self.example_button = ttk.Button(caption, text="打开示例", command=lambda: self.open(project=EXAMPLE, overview=True))
        self.example_button.pack(side="right", padx=(12, 0))
        ttk.Label(caption, text="明昼试验机", style="Section.TLabel").pack(anchor="w")
        ttk.Label(caption, text="PLZ-05  ·  示例涂装方案", style="Small.TLabel").pack(anchor="w")
        if not EXAMPLE.is_file():
            self.example_button.state(["disabled"])
        self.stage = tk.Canvas(feature, bg=STAGE, highlightthickness=0, width=1, height=1)
        self.stage.pack(fill="both", expand=True)
        try:
            path = COVER if COVER.is_file() else ROOT / "assets/studio-cover.png"
            with Image.open(path) as image:
                self.original = image.convert("RGB")
        except OSError:
            self.original = None
        if self.original:
            self.stage.configure(background="#%02x%02x%02x" % self.original.getpixel((0, 0)))
        self.stage.bind("<Configure>", self.fit_cover)
        localize_window(window)
        self.new_button.focus_set()

    def fit_cover(self, event):
        canvas = self.stage
        if not self.original or event.width < 4 or event.height < 4:
            return
        fitted = ImageOps.contain(self.original, (event.width, event.height), Image.Resampling.LANCZOS)
        self.cover = ImageTk.PhotoImage(fitted, master=self)
        canvas.delete("hero")
        canvas.create_image(event.width // 2, event.height // 2, image=self.cover, tags="hero")

    def choose_project(self):
        path = filedialog.askopenfilename(parent=self.window, title=tr("打开涂装方案"), initialdir=EXAMPLE.parent,
                                          filetypes=[(tr("涂装方案"), "*.json")])
        if path:
            self.open(project=path)

    def choose_vehicle(self, *, community=False):
        from white_model_dialog import open_dialog
        opener = (lambda vehicle: self.open(vehicle=vehicle, community=True)) if community else self.open
        open_dialog(self.window, opener).grab_set()

    def open(self, vehicle=None, project=None, *, overview=False, community=False):
        self.status.set("正在载入涂装方案…" if project else "正在载入载具白模…")
        studio = open_editor(self.window, vehicle=vehicle, project=project)
        if not studio:
            self.status.set("")
            return False
        if overview:
            studio.view.set("右前斜视")
            studio.whole()
        self.destroy()
        if community:
            from studio_game_actions import import_skin
            studio.window.after_idle(lambda: import_skin(studio))
        return True
