"""Desktop workspace palette, typography and accessible button states."""
import tkinter as tk
from tkinter import ttk

from PIL import Image, ImageDraw, ImageTk


SHELL = "#171819"
PANEL = "#242527"
FIELD = "#1b1c1e"
STAGE = "#1c2328"
BUTTON = "#333537"
LINE = "#414346"
INK = "#f4f4f2"
MUTED = "#b1b2b5"
ACCENT = "#a4dfcf"
SELECT = "#344743"
FONT = "Microsoft YaHei UI"


def title_bar(window, title, context=None):
    bar = ttk.Frame(window, style="Shell.TFrame", padding=(16, 8))
    bar.pack(fill="x")
    mark = tk.Canvas(bar, width=23, height=25, bg=SHELL, highlightthickness=0)
    mark.pack(side="left", padx=(0, 10))
    for offset in (0, 5, 10):
        mark.create_line(2, 9 + offset, 11, 4 + offset, 20, 9 + offset,
                         fill=INK if offset == 0 else MUTED, width=2, joinstyle="round")
    ttk.Label(bar, text=title, style="Brand.TLabel").pack(side="left")
    if context:
        ttk.Label(bar, text=context, style="HeaderMeta.TLabel").pack(side="right")
    return bar


def theme(window):
    style = ttk.Style(window)
    if style.theme_use() != "clam":
        style.theme_use("clam")
    window.configure(background=PANEL)
    root = window._root()
    style.configure(".", font=(FONT, 10), foreground=INK, background=PANEL,
                    fieldbackground=FIELD, bordercolor=LINE, lightcolor=LINE, darkcolor=LINE,
                    troughcolor=FIELD, selectbackground=SELECT, selectforeground=INK)
    for name, color in (("Shell", SHELL), ("Stage", STAGE)):
        style.configure(name + ".TFrame", background=color)
    style.configure("Brand.TLabel", font=(FONT, 14, "bold"), background=SHELL)
    style.configure("HeaderMeta.TLabel", font=(FONT, 10), foreground=MUTED, background=SHELL)
    style.configure("Title.TLabel", font=(FONT, 22, "bold"))
    style.configure("Section.TLabel", font=(FONT, 11, "bold"))
    style.configure("Small.TLabel", foreground=MUTED, font=(FONT, 9))
    style.configure("Accent.TLabel", foreground=ACCENT, font=(FONT, 10, "bold"))

    # Nine-slice images keep round corners and a visible keyboard focus ring at every button width.
    if not hasattr(root, "_studio_button_images"):
        root._studio_button_images = []
        for name, normal, hover, pressed, disabled, backdrop in (
                ("Studio", BUTTON, "#434547", "#282b2c", "#292b2c", PANEL),
                ("Primary", "#e5e7e5", "#ffffff", "#c6ccca", "#343739", PANEL),
                ("Header", BUTTON, "#434547", "#282b2c", "#242527", SHELL),
                ("HeaderPrimary", "#e5e7e5", "#ffffff", "#c6ccca", "#343739", SHELL)):
            def shape(fill, edge=None):
                tile = Image.new("RGB", (63, 63), backdrop)
                ImageDraw.Draw(tile).rounded_rectangle((0, 0, 62, 62), radius=20, fill=fill,
                                                       outline=edge or fill, width=4)
                photo = ImageTk.PhotoImage(tile.resize((21, 21), Image.Resampling.LANCZOS), master=root)
                root._studio_button_images.append(photo)
                return photo
            style.element_create(name + ".surface", "image", shape(normal),
                                 ("disabled", shape(disabled)), ("pressed", shape(pressed)),
                                 ("focus", shape(normal, ACCENT if "Primary" not in name else "#599c8c")),
                                 ("active", shape(hover)), border=8, sticky="nsew")
        chevron = Image.new("RGBA", (27, 15))
        ImageDraw.Draw(chevron).line(((2, 2), (13, 12), (24, 2)), fill=MUTED, width=4)
        arrow = ImageTk.PhotoImage(chevron.resize((9, 5), Image.Resampling.LANCZOS), master=root)
        root._studio_button_images.append(arrow)
        style.element_create("Studio.chevron", "image", arrow)
        mark = Image.new("RGBA", (39, 30))
        off = ImageTk.PhotoImage(mark.resize((13, 10)), master=root)
        pen = ImageDraw.Draw(mark)
        pen.rounded_rectangle((0, 0, 29, 29), radius=7, fill=ACCENT)
        pen.line(((6, 15), (12, 21), (24, 8)), fill=SHELL, width=4)
        on = ImageTk.PhotoImage(mark.resize((13, 10), Image.Resampling.LANCZOS), master=root)
        root._studio_button_images.extend((off, on))
        style.element_create("Pick.mark", "image", off, ("selected", on))
    for name, element in (("TButton", "Studio.surface"), ("Go.TButton", "Primary.surface"),
                          ("Header.TButton", "Header.surface"), ("HeaderGo.TButton", "HeaderPrimary.surface")):
        style.layout(name, [(element, {"sticky": "nswe", "children": [
            ("Button.padding", {"sticky": "nswe", "children": [("Button.label", {"sticky": "nswe"})]})]})])
        style.configure(name, padding=(8, 3), width=0, borderwidth=0, anchor="center",
                        foreground=SHELL if "Go." in name else INK)
        style.map(name, foreground=[("disabled", "#929397")])
    style.layout("Pick.TButton", [("Studio.surface", {"sticky": "nsew", "children": [
        ("Button.padding", {"sticky": "nsew", "children": [
            ("Pick.mark", {"side": "left", "sticky": "w"}),
            ("Button.label", {"side": "left", "sticky": "ew"})]})]})])
    style.configure("Pick.TButton", padding=(4, 3))
    style.map("Pick.TButton", foreground=[("selected", ACCENT)])
    for name, surface in (("TMenubutton", "Studio.surface"), ("Header.TMenubutton", "Header.surface")):
        style.layout(name, [(surface, {"sticky": "nsew", "children": [
            ("Menubutton.padding", {"sticky": "nsew", "children": [
                ("Studio.chevron", {"side": "right", "sticky": "e"}),
                ("Menubutton.label", {"side": "left", "sticky": "w"})]})]})])
        style.configure(name, padding=(8, 3), width=0, font=(FONT, 10), foreground=INK, anchor="w")
    style.configure("TEntry", padding=(6, 4), insertcolor=INK)
    style.configure("TCombobox", padding=(6, 4), arrowsize=10, arrowcolor=MUTED,
                    bordercolor=LINE, darkcolor=FIELD, lightcolor=FIELD, background=FIELD)
    style.map("TCombobox", fieldbackground=[("readonly", FIELD)], foreground=[("readonly", INK)],
              bordercolor=[("focus", "#788783"), ("!focus", LINE)],
              lightcolor=[("readonly", FIELD)], darkcolor=[("readonly", FIELD)],
              background=[("readonly", FIELD)], arrowcolor=[("readonly", MUTED)])
    style.map("TCheckbutton", background=[("active", PANEL)])
    style.configure("TNotebook", tabmargins=0, borderwidth=0, bordercolor=PANEL, lightcolor=PANEL, darkcolor=PANEL)
    style.configure("TNotebook.Tab", background=PANEL, foreground=MUTED, padding=(12, 6), borderwidth=0)
    style.map("TNotebook.Tab", background=[("selected", BUTTON), ("active", "#303234")],
              foreground=[("selected", INK)], padding=[("selected", (12, 6))],
              lightcolor=[("selected", BUTTON), ("!selected", PANEL)],
              bordercolor=[("selected", BUTTON), ("!selected", PANEL)],
              expand=[("selected", (0, 0, 0, 0))])
    style.configure("Treeview", background=FIELD, fieldbackground=FIELD, rowheight=32, borderwidth=0,
                    foreground=INK)
    style.map("Treeview", background=[("selected", SELECT)], foreground=[("selected", INK)])
    style.configure("Treeview.Heading", background=BUTTON, foreground=INK, padding=(8, 5))
    style.map("Treeview.Heading", background=[("active", "#434547")])
    style.configure("TSeparator", background=LINE)
    style.layout("Vertical.TScrollbar", [("Vertical.Scrollbar.trough", {"sticky": "ns", "children": [
        ("Vertical.Scrollbar.thumb", {"sticky": "nswe", "expand": 1})]})])
    style.configure("Vertical.TScrollbar", background=LINE, troughcolor=PANEL, relief="flat", width=7,
                    bordercolor=PANEL, lightcolor=LINE, darkcolor=LINE, arrowsize=7,
                    gripcount=0, borderwidth=0)
    style.map("Vertical.TScrollbar", background=[("active", "#626568")])
    window.option_add("*Toplevel.background", PANEL)
    window.option_add("*TCombobox*Listbox.background", FIELD)
    window.option_add("*TCombobox*Listbox.foreground", INK)
    window.option_add("*TCombobox*Listbox.selectBackground", SELECT)
    for option, color in (("background", PANEL), ("foreground", INK),
                          ("activeBackground", SELECT), ("activeForeground", INK)):
        window.option_add("*Menu." + option, color)
