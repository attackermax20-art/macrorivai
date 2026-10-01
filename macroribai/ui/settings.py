"""Settings window: app-style layout (sidebar + pages), dark theme.

Pages: Game Screen (detect/clear area) · Snips · Click Points
(each list: create, preview, rename, redo, delete).
"""
import os
import tkinter as tk
from tkinter import messagebox

import customtkinter as ctk
from PIL import Image, ImageDraw, ImageGrab

from .. import config, points, screen, snips
from .snip import PointOverlay, SnipOverlay

KEY = "#010203"
GREEN = "#00e05a"
ACCENT = "#12b8b8"        # logo teal
ACCENT_HOVER = "#0e9696"
DANGER = "#e5484d"
DANGER_TEXT = "#d93036"
DANGER_HOVER = "#fdecec"
SIDEBAR_BG = "#f4f6f8"
CONTENT_BG = "#ffffff"
CARD_BG = "#f8fafb"
CELL_BG = "#eef1f4"
BORDER = "#e3e7ec"
TEXT = "#1f2937"
MUTED = "#6b7280"
NAV_HOVER = "#e6eaee"
NO_SNIP = "(none)"
GHOST = {"fg_color": "transparent", "border_width": 1, "border_color": "#d1d5db",
         "hover_color": "#eef2f5", "text_color": TEXT}
LOGO = os.path.join(os.path.dirname(os.path.dirname(__file__)), "assets", "logo_round.png")

ctk.set_appearance_mode("light")


class AreaConfirmOverlay(tk.Toplevel):
    """Fullscreen see-through layer with a green box on the detected area + Confirm/Cancel."""

    def __init__(self, master, region, on_confirm):
        super().__init__(master)
        self.on_confirm = on_confirm
        self.region = region
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.config(bg=KEY)
        self.attributes("-transparentcolor", KEY)
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        self.geometry(f"{sw}x{sh}+0+0")

        c = tk.Canvas(self, bg=KEY, highlightthickness=0, width=sw, height=sh)
        c.pack()
        x, y, w, h = region
        c.create_rectangle(x, y, x + w, y + h, outline=GREEN, width=4)
        c.create_text(x + 10, y + 10, anchor="nw", fill=GREEN, font=("Segoe UI", 12, "bold"),
                      text=f"Area screen: {w}x{h} @ ({x},{y})")

        bar = tk.Frame(c, bg="#1e1e1e", padx=8, pady=8)
        tk.Label(bar, text="Ito ba ang game screen?", fg="white", bg="#1e1e1e",
                 font=("Segoe UI", 11)).pack(side="top", pady=(0, 6))
        tk.Button(bar, text="✅ Confirm area screen", bg=GREEN, font=("Segoe UI", 10, "bold"),
                  command=self.confirm).pack(side="left", padx=4)
        tk.Button(bar, text="Cancel", command=self.destroy).pack(side="left", padx=4)
        bx = min(max(x + w // 2, 150), sw - 150)
        by = min(max(y + h // 2, 50), sh - 50)
        c.create_window(bx, by, window=bar)
        self.bind("<Escape>", lambda e: self.destroy())
        self.focus_force()

    def confirm(self):
        self.on_confirm(self.region)
        self.destroy()


class FlashBox(tk.Toplevel):
    """Briefly outlines a screen box in green (used by snip Preview)."""

    def __init__(self, master, box, label, ms=1800):
        super().__init__(master)
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.config(bg=KEY)
        self.attributes("-transparentcolor", KEY)
        x, y, w, h = box
        pad = 22
        self.geometry(f"{w + 2 * pad}x{h + 2 * pad}+{x - pad}+{y - pad}")
        c = tk.Canvas(self, bg=KEY, highlightthickness=0, width=w + 2 * pad, height=h + 2 * pad)
        c.pack()
        c.create_rectangle(pad, pad, pad + w, pad + h, outline=GREEN, width=3)
        c.create_text(pad, pad - 4, anchor="sw", text=label, fill=GREEN, font=("Segoe UI", 10, "bold"))
        self.after(ms, self.destroy)


class SettingsWindow(ctk.CTkToplevel):
    PAGES = ("Game Screen", "Snips", "Click Points")

    def __init__(self, master):
        super().__init__(master)
        self.title("Macroribai — Settings")
        self.geometry("760x480")
        self.minsize(700, 420)
        self.configure(fg_color=CONTENT_BG)
        self.attributes("-alpha", 0.96)  # slightly see-through
        self.attributes("-topmost", True)  # open in front; afterwards stay on top only if pinned
        self.after(200, lambda: self.attributes("-topmost", bool(config.get("settings_pinned"))))
        self._logo = None
        self._thumbs = []  # keep CTkImage refs alive

        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self._build_sidebar()
        self.content = ctk.CTkFrame(self, fg_color=CONTENT_BG, corner_radius=0)
        self.content.grid(row=0, column=1, sticky="nsew", padx=18, pady=14)
        self.show_page("Game Screen")

    # ---------- layout ----------
    def _build_sidebar(self):
        bar = ctk.CTkFrame(self, width=165, fg_color=SIDEBAR_BG, corner_radius=0)
        bar.grid(row=0, column=0, sticky="nsw")
        ctk.CTkFrame(self, width=1, fg_color=BORDER, corner_radius=0).grid(row=0, column=0, sticky="nse")
        bar.grid_propagate(False)
        bar.pack_propagate(False)
        head = ctk.CTkFrame(bar, fg_color="transparent")
        head.pack(fill="x", padx=12, pady=(18, 20))
        try:
            self._logo = ctk.CTkImage(Image.open(LOGO), size=(30, 30))
            ctk.CTkLabel(head, image=self._logo, text="").pack(side="left")
        except OSError:
            pass
        ctk.CTkLabel(head, text="Macroribai", text_color=TEXT,
                     font=ctk.CTkFont("Segoe UI", 15, "bold")).pack(side="left", padx=8)

        self.nav = {}
        for name in self.PAGES:
            b = ctk.CTkButton(bar, text=name, anchor="w", height=38, corner_radius=8,
                              fg_color="transparent", hover_color=NAV_HOVER, text_color=TEXT,
                              font=ctk.CTkFont("Segoe UI", 13),
                              command=lambda n=name: self.show_page(n))
            b.pack(fill="x", padx=12, pady=2)
            self.nav[name] = b
        ctk.CTkLabel(bar, text="Auto-saved", text_color=MUTED,
                     font=ctk.CTkFont("Segoe UI", 10)).pack(side="bottom", pady=(4, 14))
        self.pin_var = tk.BooleanVar(value=bool(config.get("settings_pinned")))
        ctk.CTkSwitch(bar, text="Pin on top", variable=self.pin_var, command=self._toggle_pin,
                      progress_color=ACCENT, text_color=TEXT,
                      font=ctk.CTkFont("Segoe UI", 12)).pack(side="bottom", anchor="w", padx=20, pady=4)

    def show_page(self, name):
        for n, b in self.nav.items():
            b.configure(fg_color=ACCENT if n == name else "transparent",
                        hover_color=ACCENT_HOVER if n == name else NAV_HOVER,
                        text_color="white" if n == name else TEXT)
        for w in self.content.winfo_children():
            w.destroy()
        self._thumbs = []
        {"Game Screen": self._page_game_screen, "Snips": self._page_snips,
         "Click Points": self._page_points}[name]()

    def _header(self, title, subtitle):
        ctk.CTkLabel(self.content, text=title, text_color=TEXT,
                     font=ctk.CTkFont("Segoe UI", 18, "bold")).pack(anchor="w")
        ctk.CTkLabel(self.content, text=subtitle, text_color=MUTED,
                     font=ctk.CTkFont("Segoe UI", 12)).pack(anchor="w", pady=(2, 16))

    def _card(self, parent=None):
        card = ctk.CTkFrame(parent or self.content, fg_color=CARD_BG, corner_radius=10,
                            border_width=1, border_color=BORDER)
        card.pack(fill="x", pady=(0, 10))
        return card

    def _danger_btn(self, parent, text, command, **kw):
        return ctk.CTkButton(parent, text=text, fg_color="transparent", border_width=1, border_color=DANGER,
                             text_color=DANGER_TEXT, hover_color=DANGER_HOVER, command=command, **kw)

    def _toggle_pin(self):
        pinned = bool(self.pin_var.get())
        config.update(settings_pinned=pinned)
        self.attributes("-topmost", pinned)

    # ---------- page: Game Screen ----------
    def _page_game_screen(self):
        self._header("Game Screen", "Kung saan nakapuwesto ang LDPlayer game sa screen mo.")
        card = self._card()
        card.grid_columnconfigure(0, weight=1)
        r = config.get("game_region")
        ctk.CTkLabel(card, text="Area Screen", text_color=TEXT, font=ctk.CTkFont("Segoe UI", 14, "bold")).grid(
            row=0, column=0, sticky="w", padx=16, pady=(14, 2))
        txt = f"{r[2]} × {r[3]}  at  ({r[0]}, {r[1]})" if r else "Wala pang naka-save"
        ctk.CTkLabel(card, text=txt, text_color=TEXT if r else MUTED,
                     font=ctk.CTkFont("Consolas", 13)).grid(row=1, column=0, sticky="w", padx=16, pady=(0, 14))
        btns = ctk.CTkFrame(card, fg_color="transparent")
        btns.grid(row=0, column=1, rowspan=2, sticky="e", padx=16)
        ctk.CTkButton(btns, text="Detect", width=100, fg_color=ACCENT, hover_color=ACCENT_HOVER,
                      command=self.detect).pack(side="left", padx=4)
        if r:
            self._danger_btn(btns, "Clear", self.clear_region, width=80).pack(side="left", padx=4)
        ctk.CTkLabel(self.content, text="Tip: mag-Detect ulit kapag inilipat o ni-resize mo ang LDPlayer window.",
                     text_color=MUTED, font=ctk.CTkFont("Segoe UI", 11)).pack(anchor="w")

    def detect(self):
        region = screen.detect_game_region()
        if not region:
            messagebox.showwarning("Detect Area Screen",
                                   "Hindi makita ang LDPlayer.\nBuksan ito (huwag naka-minimize) at subukan ulit.",
                                   parent=self)
            return
        AreaConfirmOverlay(self, region, self._save_region)

    def _save_region(self, region):
        config.update(game_region=region)
        self.show_page("Game Screen")

    def clear_region(self):
        if messagebox.askyesno("Clear area", "Burahin ang naka-save na area screen?", parent=self):
            config.update(game_region=None)
            self.show_page("Game Screen")

    # ---------- page: Snips (CRUD) ----------
    def _page_snips(self):
        top = ctk.CTkFrame(self.content, fg_color="transparent")
        top.pack(fill="x")
        left = ctk.CTkFrame(top, fg_color="transparent")
        left.pack(side="left", fill="x", expand=True)
        ctk.CTkLabel(left, text="Snips", text_color=TEXT, font=ctk.CTkFont("Segoe UI", 18, "bold")).pack(anchor="w")
        ctk.CTkLabel(left, text="Mga larawan na hahanapin ng bot sa screen (relative sa game area).",
                     text_color=MUTED, font=ctk.CTkFont("Segoe UI", 12)).pack(anchor="w", pady=(2, 0))
        ctk.CTkButton(top, text="+  New Snip", width=120, height=36, fg_color=ACCENT,
                      hover_color=ACCENT_HOVER, font=ctk.CTkFont("Segoe UI", 13, "bold"),
                      command=lambda: self.snip()).pack(side="right")

        # no textvariable: in customtkinter it hides the placeholder text
        self.search = ctk.CTkEntry(self.content, placeholder_text="Search snips...", height=34,
                                   fg_color="white", border_color="#d1d5db", text_color=TEXT)
        self.search.pack(fill="x", pady=(16, 10))
        self.search.bind("<KeyRelease>", lambda e: self._fill_snip_list())
        self.snip_list = ctk.CTkScrollableFrame(self.content, fg_color="transparent",
                                                scrollbar_button_color="#d1d5db", scrollbar_button_hover_color="#b8bec6")
        self.snip_list.pack(fill="both", expand=True)
        self._fill_snip_list()

    def _fill_snip_list(self):
        for w in self.snip_list.winfo_children():
            w.destroy()
        self._thumbs = []
        q = self.search.get().strip().lower()
        items = [(n, i) for n, i in snips.load_all().items() if q in n.lower()]
        if not items:
            ctk.CTkLabel(self.snip_list, text="Wala pang snip. Click '+ New Snip' para gumawa." if not q
                         else "Walang tugma.", text_color=MUTED).pack(pady=30)
            return
        for name, info in items:
            self._snip_row(name, info)

    def _snip_row(self, name, info):
        row = self._card(self.snip_list)
        row.grid_columnconfigure(0, weight=1)
        n = len(info["images"])
        head = ctk.CTkFrame(row, fg_color="transparent")
        head.grid(row=0, column=0, sticky="w", padx=14, pady=(10, 4))
        ctk.CTkLabel(head, text=name, text_color=TEXT, font=ctk.CTkFont("Segoe UI", 14, "bold")).pack(side="left")
        ctk.CTkLabel(head, text=f"  {n} image{'s' if n != 1 else ''}", text_color=MUTED,
                     font=ctk.CTkFont("Segoe UI", 12)).pack(side="left")

        btns = ctk.CTkFrame(row, fg_color="transparent")
        btns.grid(row=0, column=1, sticky="e", padx=12, pady=(10, 4))
        small = {"width": 62, "height": 26, "font": ctk.CTkFont("Segoe UI", 11)}
        ghost = GHOST
        add_btn = ctk.CTkButton(btns, text="+ Image ▾", fg_color=ACCENT, hover_color=ACCENT_HOVER, **small)
        add_btn.configure(command=lambda b=add_btn: self._add_image_menu(name, b))
        add_btn.pack(side="left", padx=2)
        ctk.CTkButton(btns, text="Preview", command=lambda: self.preview_snip(name), **small, **ghost).pack(side="left", padx=2)
        ctk.CTkButton(btns, text="Rename", command=lambda: self.rename_snip(name), **small, **ghost).pack(side="left", padx=2)
        self._danger_btn(btns, "Delete", lambda: self.delete_snip(name), **small).pack(side="left", padx=2)

        # image strip: each variant with its coords and its own remove (✕)
        strip = ctk.CTkFrame(row, fg_color="transparent")
        strip.grid(row=1, column=0, columnspan=2, sticky="w", padx=10, pady=(0, 10))
        for i, im in enumerate(info["images"]):
            cell = ctk.CTkFrame(strip, fg_color=CELL_BG, corner_radius=8)
            cell.pack(side="left", padx=4)
            try:
                img = Image.open(os.path.join(snips.SNIP_DIR, im["file"]))
                img.thumbnail((64, 64))
                thumb = ctk.CTkImage(img, size=img.size)
                self._thumbs.append(thumb)
                ctk.CTkLabel(cell, image=thumb, text="", width=70, height=70).pack(padx=6, pady=(6, 0))
            except OSError:
                ctk.CTkLabel(cell, text="(missing)", text_color=MUTED, width=70, height=70).pack(padx=6, pady=(6, 0))
            rx, ry, rw, rh = im["rel"]
            ctk.CTkLabel(cell, text=f"x{rx:.3f} y{ry:.3f}", text_color=MUTED,
                         font=ctk.CTkFont("Consolas", 9)).pack()
            ctk.CTkButton(cell, text="✕ Remove", width=70, height=22, font=ctk.CTkFont("Segoe UI", 10),
                          fg_color="transparent", text_color=DANGER_TEXT, hover_color=DANGER_HOVER,
                          command=lambda i=i: self.remove_snip_image(name, i)).pack(pady=(0, 6))

    # Create (new snip, or one more image for an existing snip)
    def snip(self, name=None):
        region = config.get("game_region")
        if not region:
            messagebox.showwarning("Snip", "I-detect muna ang Area Screen (Game Screen page).", parent=self)
            return
        self._hide_for_capture()  # our own windows must not be in the screenshot
        self.after(250, lambda: SnipOverlay(self, region, lambda img, box: self._snip_done(img, box, name),
                                            on_close=self._restore_windows))

    def _add_image_menu(self, name, button):
        """+ Image: same area as the first image (instant), or draw a new area."""
        menu = tk.Menu(self, tearoff=0, font=("Segoe UI", 10), bg="white", fg=TEXT,
                       activebackground=ACCENT, activeforeground="white", bd=0)
        menu.add_command(label="  Same area (auto)", command=lambda: self.add_same_area(name))
        menu.add_command(label="  New snip (i-drag)", command=lambda: self.snip(name))
        menu.tk_popup(button.winfo_rootx(), button.winfo_rooty() + button.winfo_height())

    # Create (one more image of an existing snip): auto-capture the same area, no dragging
    def add_same_area(self, name):
        region = config.get("game_region")
        info = snips.load_all().get(name)
        if not region or not info:
            messagebox.showwarning("Snip", "I-detect muna ang Area Screen (Game Screen page).", parent=self)
            return
        x, y, w, h = snips.to_screen(info["images"][0]["rel"], region)
        self._hide_for_capture()  # our own windows must not be in the screenshot

        def grab():
            try:
                img = ImageGrab.grab((x, y, x + w, y + h))
            finally:
                self._restore_windows()
            snips.add_image(name, img, (x, y, x + w, y + h), region)
            self._fill_snip_list()
            FlashBox(self, (x, y, w, h), f"{name} #{len(info['images']) + 1}", ms=1000)

        self.after(250, grab)

    def _restore_windows(self):
        self.master.deiconify()
        for w in getattr(self, "_hidden", []):
            if w.winfo_exists():
                w.deiconify()
        self.deiconify()
        self.lift()

    def _snip_done(self, img, box, name=None):
        if name is None:
            name = self._ask_name("New Snip", "Pangalan ng snip (hal. attack_button):")
            if not name:
                return
            if name in snips.load_all() and not messagebox.askyesno(
                    "Snip", f"May '{name}' na. Idagdag ito bilang isa pang image ng '{name}'?", parent=self):
                return
        snips.add_image(name, img, box, config.get("game_region"))
        self.show_page("Snips")

    # Read (verify on screen): outlines every image's spot
    def preview_snip(self, name):
        region = config.get("game_region")
        info = snips.load_all().get(name)
        if not region or not info:
            messagebox.showwarning("Preview", "Kailangan ng Area Screen para ma-preview.", parent=self)
            return
        for i, im in enumerate(info["images"], 1):
            FlashBox(self, snips.to_screen(im["rel"], region), f"{name} #{i}")

    # Delete one image
    def remove_snip_image(self, name, index):
        info = snips.load_all().get(name)
        if not info:
            return
        last = len(info["images"]) == 1
        msg = (f"Ito na lang ang image ng '{name}'. Mabubura rin ang snip mismo. Ituloy?" if last
               else f"Alisin ang image #{index + 1} ng '{name}'?")
        if messagebox.askyesno("Remove image", msg, parent=self):
            snips.remove_image(name, index)
            if last:
                points.relink_snip(name, None)
            self._fill_snip_list()

    # Update (name)
    def rename_snip(self, name):
        new = self._ask_name("Rename", f"Bagong pangalan para sa '{name}':", initial=name)
        if not new or new == name:
            return
        if not snips.rename(name, new):
            messagebox.showwarning("Rename", f"May '{new}' na.", parent=self)
            return
        points.relink_snip(name, new)
        self._fill_snip_list()

    # Delete
    def delete_snip(self, name):
        if messagebox.askyesno("Delete snip", f"Burahin ang '{name}'?\nMabubura rin ang lahat ng image nito.", parent=self):
            snips.delete(name)
            points.relink_snip(name, None)
            self._fill_snip_list()

    def _hide_for_capture(self):
        root = self.master
        self._hidden = [w for w in root.winfo_children()
                        if isinstance(w, tk.Toplevel) and w is not self and w.winfo_viewable()]
        for w in self._hidden:
            w.withdraw()
        self.withdraw()
        root.withdraw()

    # ---------- page: Click Points (CRUD) ----------
    def _page_points(self):
        top = ctk.CTkFrame(self.content, fg_color="transparent")
        top.pack(fill="x")
        left = ctk.CTkFrame(top, fg_color="transparent")
        left.pack(side="left", fill="x", expand=True)
        ctk.CTkLabel(left, text="Click Points", text_color=TEXT, font=ctk.CTkFont("Segoe UI", 18, "bold")).pack(anchor="w")
        ctk.CTkLabel(left, text="Eksaktong lugar na iki-click ng bot. Ikaw mismo ang pipili (relative sa game area).",
                     text_color=MUTED, font=ctk.CTkFont("Segoe UI", 12)).pack(anchor="w", pady=(2, 0))
        ctk.CTkButton(top, text="+  New Point", width=120, height=36, fg_color=ACCENT,
                      hover_color=ACCENT_HOVER, font=ctk.CTkFont("Segoe UI", 13, "bold"),
                      command=lambda: self.pick_point()).pack(side="right")
        self.point_search = ctk.CTkEntry(self.content, placeholder_text="Search points...", height=34,
                                   fg_color="white", border_color="#d1d5db", text_color=TEXT)
        self.point_search.pack(fill="x", pady=(16, 10))
        self.point_search.bind("<KeyRelease>", lambda e: self._fill_point_list())
        self.point_list = ctk.CTkScrollableFrame(self.content, fg_color="transparent",
                                                scrollbar_button_color="#d1d5db", scrollbar_button_hover_color="#b8bec6")
        self.point_list.pack(fill="both", expand=True)
        self._fill_point_list()

    def _fill_point_list(self):
        for w in self.point_list.winfo_children():
            w.destroy()
        self._thumbs = []
        q = self.point_search.get().strip().lower()
        items = [(n, i) for n, i in (config.get("points") or {}).items() if q in n.lower()]
        if not items:
            ctk.CTkLabel(self.point_list, text="Wala pang point. Click '+ New Point' para gumawa." if not q
                         else "Walang tugma.", text_color=MUTED).pack(pady=30)
            return
        for name, info in items:
            self._point_row(name, info)

    def _point_row(self, name, info):
        row = self._card(self.point_list)
        row.grid_columnconfigure(1, weight=1, minsize=150)
        thumb = None
        if info.get("file"):
            try:
                img = Image.open(os.path.join(points.POINT_DIR, info["file"])).convert("RGB")
                d = ImageDraw.Draw(img)
                cx, cy = img.width // 2, img.height // 2  # mark the clicked spot
                d.line((cx - 7, cy, cx + 7, cy), fill=GREEN, width=2)
                d.line((cx, cy - 7, cx, cy + 7), fill=GREEN, width=2)
                thumb = ctk.CTkImage(img, size=(56, 56))
                self._thumbs.append(thumb)
            except OSError:
                thumb = None
        if thumb:
            ctk.CTkLabel(row, image=thumb, text="", width=60, height=60).grid(
                row=0, column=0, rowspan=3, padx=12, pady=10)
        else:
            ctk.CTkLabel(row, text="+", text_color=ACCENT, width=60, font=ctk.CTkFont("Segoe UI", 24)).grid(
                row=0, column=0, rowspan=3, padx=12, pady=10)
        rx, ry = info["rel"]
        ctk.CTkLabel(row, text=name, text_color=TEXT, font=ctk.CTkFont("Segoe UI", 14, "bold")).grid(
            row=0, column=1, sticky="sw", pady=(10, 0))
        ctk.CTkLabel(row, text=f"x {rx:.4f}  y {ry:.4f}", text_color=MUTED,
                     font=ctk.CTkFont("Consolas", 11)).grid(row=1, column=1, sticky="nw")
        # which snip this click belongs to (e.g. "Attack" point -> "Attack_Button" snip)
        info_line = ctk.CTkFrame(row, fg_color="transparent")
        info_line.grid(row=2, column=1, columnspan=2, sticky="w", pady=(2, 10))
        ctk.CTkLabel(info_line, text="Snip:", text_color=MUTED,
                     font=ctk.CTkFont("Segoe UI", 11)).pack(side="left")
        choices = [NO_SNIP] + list(snips.load_all())
        current = info.get("snip") if info.get("snip") in choices else NO_SNIP
        ctk.CTkOptionMenu(info_line, values=choices, width=130, height=24,
                          font=ctk.CTkFont("Segoe UI", 11), dropdown_font=ctk.CTkFont("Segoe UI", 11),
                          fg_color="white", button_color=ACCENT, button_hover_color=ACCENT_HOVER,
                          text_color=TEXT, dropdown_fg_color="white", dropdown_text_color=TEXT,
                          dropdown_hover_color=NAV_HOVER, variable=tk.StringVar(value=current),
                          command=lambda v: points.assign_snip(name, None if v == NO_SNIP else v)
                          ).pack(side="left", padx=(4, 0))
        btns = ctk.CTkFrame(row, fg_color="transparent")
        btns.grid(row=0, column=2, rowspan=2, padx=(4, 10), pady=(10, 0))
        small = {"width": 62, "height": 26, "font": ctk.CTkFont("Segoe UI", 11)}
        ghost = GHOST
        ctk.CTkButton(btns, text="Preview", command=lambda: self.preview_point(name), **small, **ghost).pack(side="left", padx=2)
        ctk.CTkButton(btns, text="Rename", command=lambda: self.rename_point(name), **small, **ghost).pack(side="left", padx=2)
        ctk.CTkButton(btns, text="Re-pick", command=lambda: self.pick_point(name), **small, **ghost).pack(side="left", padx=2)
        self._danger_btn(btns, "Delete", lambda: self.delete_point(name), **small).pack(side="left", padx=2)

    # Create / Update (spot)
    def pick_point(self, name=None):
        region = config.get("game_region")
        if not region:
            messagebox.showwarning("Click Point", "I-detect muna ang Area Screen (Game Screen page).", parent=self)
            return
        self._hide_for_capture()
        self.after(250, lambda: PointOverlay(self, region, lambda x, y, t: self._point_done(x, y, t, name),
                                             on_close=self._restore_windows))

    def _point_done(self, x, y, thumb, name=None):
        if name is None:
            name = self._ask_name("New Point", "Pangalan ng click point (hal. attack_button):")
            if not name:
                return
            if name in (config.get("points") or {}) and not messagebox.askyesno(
                    "Click Point", f"May '{name}' na. Palitan?", parent=self):
                return
        points.save(name, x, y, config.get("game_region"), thumb)
        self.show_page("Click Points")

    # Read (verify on screen)
    def preview_point(self, name):
        region = config.get("game_region")
        info = (config.get("points") or {}).get(name)
        if not region or not info:
            messagebox.showwarning("Preview", "Kailangan ng Area Screen para ma-preview.", parent=self)
            return
        x, y = points.to_screen(info["rel"], region)
        FlashBox(self, (x - 10, y - 10, 20, 20), name)

    # Update (name)
    def rename_point(self, name):
        new = self._ask_name("Rename", f"Bagong pangalan para sa '{name}':", initial=name)
        if not new or new == name:
            return
        if not points.rename(name, new):
            messagebox.showwarning("Rename", f"May '{new}' na.", parent=self)
            return
        self._fill_point_list()

    # Delete
    def delete_point(self, name):
        if messagebox.askyesno("Delete point", f"Burahin ang '{name}'?", parent=self):
            points.delete(name)
            self._fill_point_list()

    def _ask_name(self, title, prompt, initial=""):
        dlg = ctk.CTkInputDialog(title=title, text=prompt, button_fg_color=ACCENT, button_hover_color=ACCENT_HOVER)
        dlg.attributes("-topmost", True)
        if initial:
            dlg.after(60, lambda: dlg._entry.insert(0, initial))
        return snips.safe_name(dlg.get_input() or "")
