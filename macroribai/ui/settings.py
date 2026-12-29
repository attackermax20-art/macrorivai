"""Settings window: app-style layout (sidebar + pages), dark theme.

Pages: Game Screen (detect/clear area) · Snips · Click Points
(each list: create, preview, rename, redo, delete).
"""
import os
import queue
import re
import threading
import tkinter as tk
import tkinter.font as tkfont
from tkinter import filedialog, messagebox

import customtkinter as ctk
from PIL import Image, ImageDraw, ImageGrab, ImageTk

from .. import app_update, attacks, bug_reports, config, device, launcher, licensing, points, screen, snips
from .file_drop import bind_file_drop
from .license_dialog import LicenseDialog
from .overlay import GameOnly
from .record_bar import RecordBar
from .snip import FlashPath, PathOverlay, PointOverlay, SnipOverlay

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
ICON = os.path.join(os.path.dirname(os.path.dirname(__file__)), "assets", "macrorivai.ico")


def apply_window_icon(win):
    """Best-effort window/taskbar icon using the Macrorivai ICO asset."""
    if not os.path.exists(ICON):
        return
    try:
        win.iconbitmap(ICON)
    except Exception:
        pass
    try:
        def _late():
            if win.winfo_exists():
                win.iconbitmap(ICON)
        win.after(250, _late)
    except Exception:
        pass

ctk.set_appearance_mode("light")


class AreaConfirmOverlay(tk.Toplevel):
    """Fullscreen see-through layer with a green box on the detected area + Confirm/Cancel."""

    def __init__(self, master, region, on_confirm):
        super().__init__(master)
        from .snip import _virtual_desktop
        self.on_confirm = on_confirm
        self.region = region
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.config(bg=KEY)
        self.attributes("-transparentcolor", KEY)
        vx, vy, vw, vh = _virtual_desktop()
        if vw <= 0 or vh <= 0:
            vx, vy = 0, 0
            vw, vh = self.winfo_screenwidth(), self.winfo_screenheight()
        self.geometry(f"{vw}x{vh}+{vx}+{vy}")

        c = tk.Canvas(self, bg=KEY, highlightthickness=0, width=vw, height=vh)
        c.pack()
        x, y, w, h = region
        rx, ry = x - vx, y - vy
        c.create_rectangle(rx, ry, rx + w, ry + h, outline=GREEN, width=4)
        c.create_text(rx + 10, ry + 10, anchor="nw", fill=GREEN, font=("Segoe UI", 12, "bold"),
                      text=f"Area screen: {w}x{h} @ ({x},{y})")

        bar = tk.Frame(c, bg="#1e1e1e", padx=8, pady=8)
        tk.Label(bar, text="Is this the game screen?", fg="white", bg="#1e1e1e",
                 font=("Segoe UI", 11)).pack(side="top", pady=(0, 6))
        tk.Button(bar, text="✅ Confirm area screen", bg=GREEN, font=("Segoe UI", 10, "bold"),
                  command=self.confirm).pack(side="left", padx=4)
        tk.Button(bar, text="Cancel", command=self.destroy).pack(side="left", padx=4)
        bx = min(max(rx + w // 2, 150), vw - 150)
        by = min(max(ry + h // 2, 50), vh - 50)
        c.create_window(bx, by, window=bar)
        self.bind("<Escape>", lambda e: self.destroy())
        self.focus_force()

    def confirm(self):
        self.on_confirm(self.region)
        self.destroy()


def _short_num(n):
    """1,411,655 -> 1.41M, 18,695 -> 18.7K."""
    if n >= 1_000_000:
        return f"{n / 1_000_000:.2f}".rstrip("0").rstrip(".") + "M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}".rstrip("0").rstrip(".") + "K"
    return str(n)


class FlashBox(GameOnly, tk.Toplevel):
    """Briefly outlines a screen box in green (used by snip Preview and the wall labels).
    over_game: only visible while LDPlayer is open and uncovered there (the bot's labels)."""

    def __init__(self, master, box, label, ms=1800, over_game=False):
        super().__init__(master)
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.config(bg=KEY)
        self.attributes("-transparentcolor", KEY)
        x, y, w, h = box
        pad = 22
        font = ("Segoe UI", 10, "bold")
        text_w = tkfont.Font(self, font=font).measure(label) + 8   # never cut the label off
        cw = max(w + 2 * pad, pad + text_w)
        self.geometry(f"{cw}x{h + 2 * pad}+{x - pad}+{y - pad}")
        c = tk.Canvas(self, bg=KEY, highlightthickness=0, width=cw, height=h + 2 * pad)
        c.pack()
        c.create_rectangle(pad, pad, pad + w, pad + h, outline=GREEN, width=3)
        c.create_text(pad, pad - 4, anchor="sw", text=label, fill=GREEN, font=font)
        if over_game:
            self.withdraw()
            self.present([(x + 3, y + 3), (x + w - 3, y + 3), (x + 3, y + h - 3), (x + w - 3, y + h - 3),
                          (x + w / 2, y + h / 2)], ms / 1000)
        else:
            self.after(ms, self.destroy)

    def _expired(self):
        self.destroy()


class RecordedSlotsOverlay(tk.Toplevel):
    """Editable troop-slot map saved as relative boxes for later inspection."""

    HANDLE = 12
    MIN_SIZE = 28

    def __init__(self, master, region, items):
        super().__init__(master)
        self.region = region
        self.items = []
        self.active = None
        self.action = None
        self.start = None
        self.original = None
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        gx, gy, gw, gh = region
        self.geometry(f"{gw}x{gh}+{gx}+{gy}")
        try:
            shot = ImageGrab.grab(bbox=(gx, gy, gx + gw, gy + gh), all_screens=True)
        except TypeError:
            shot = ImageGrab.grab(bbox=(gx, gy, gx + gw, gy + gh))
        self._background = ImageTk.PhotoImage(shot)
        c = self.c = tk.Canvas(self, highlightthickness=0, width=gw, height=gh, cursor="arrow")
        c.pack()
        c.create_image(0, 0, image=self._background, anchor="nw")
        for raw in items:
            box, label, point = raw[:3]
            key = raw[3] if len(raw) > 3 else label
            x, y, w, h = box
            local_point = [point[0] - gx, point[1] - gy] if point is not None else None
            self.items.append({"box": [x - gx, y - gy, w, h], "label": label,
                               "point": local_point, "key": key})

        self._draw()
        bar = tk.Frame(c, bg="#17231d", padx=9, pady=7)
        tk.Label(bar, text="Drag a box to move · drag □ to resize", fg="white", bg="#17231d",
                 font=("Segoe UI", 10, "bold")).pack(side="left", padx=(0, 10))
        tk.Button(bar, text="Save boxes", bg=GREEN, activebackground=GREEN,
                  font=("Segoe UI", 10, "bold"), command=self._save).pack(side="left", padx=3)
        tk.Button(bar, text="Cancel", command=self.destroy).pack(side="left", padx=3)
        c.create_window(gw // 2, 30, window=bar, tags="toolbar")
        c.bind("<ButtonPress-1>", self._press)
        c.bind("<B1-Motion>", self._drag)
        c.bind("<ButtonRelease-1>", self._release)
        self.bind("<Escape>", lambda _e: self.destroy())
        self.focus_force()

    def _draw(self):
        self.c.delete("boxes")
        for i, item in enumerate(self.items):
            x, y, w, h = item["box"]
            tag = f"box_{i}"
            self.c.create_rectangle(x, y, x + w, y + h, outline=GREEN, width=3,
                                    tags=("boxes", tag))
            if item["label"]:
                self.c.create_rectangle(x + 5, y + 5, x + 55, y + 29, fill="#17231d",
                                        outline=GREEN, width=2, tags=("boxes", tag))
                self.c.create_text(x + 30, y + 17, text=item["label"], fill=GREEN,
                                   font=("Segoe UI", 11, "bold"), anchor="center", tags=("boxes", tag))
            if item["point"] is not None:
                px, py = item["point"]
                self.c.create_oval(px - 6, py - 6, px + 6, py + 6, fill=GREEN,
                                   outline="#062f18", width=2, tags=("boxes", "points"))
            self.c.create_rectangle(x + w - self.HANDLE, y + h - self.HANDLE, x + w, y + h,
                                    fill=GREEN, outline="#062f18", width=2, tags=("boxes", tag))

    def _hit(self, x, y):
        for i in range(len(self.items) - 1, -1, -1):
            bx, by, bw, bh = self.items[i]["box"]
            if bx <= x <= bx + bw and by <= y <= by + bh:
                resize = x >= bx + bw - self.HANDLE and y >= by + bh - self.HANDLE
                return i, "resize" if resize else "move"
        return None, None

    def _press(self, event):
        self.active, self.action = self._hit(event.x, event.y)
        if self.active is None:
            return
        self.start = (event.x, event.y)
        self.original = list(self.items[self.active]["box"])
        self.c.config(cursor="sizing" if self.action == "resize" else "fleur")

    def _drag(self, event):
        if self.active is None:
            return
        _gx, _gy, gw, gh = self.region
        x, y, w, h = self.original
        dx, dy = event.x - self.start[0], event.y - self.start[1]
        if self.action == "move":
            x = min(max(0, x + dx), max(0, gw - w))
            y = min(max(0, y + dy), max(0, gh - h))
        else:
            w = min(max(self.MIN_SIZE, w + dx), max(self.MIN_SIZE, gw - x))
            h = min(max(self.MIN_SIZE, h + dy), max(self.MIN_SIZE, gh - y))
        self.items[self.active]["box"] = [x, y, w, h]
        self._draw()

    def _release(self, _event):
        self.active = self.action = self.start = self.original = None
        self.c.config(cursor="arrow")

    def _save(self):
        _gx, _gy, gw, gh = self.region
        saved = dict(config.get("attack_slot_box_overrides") or {})
        for item in self.items:
            x, y, w, h = item["box"]
            saved[item["key"]] = [x / gw, y / gh, w / gw, h / gh]
        config.update(attack_slot_box_overrides=saved)
        self.destroy()


class SettingsWindow(ctk.CTkToplevel):
    PAGES = ("Game Screen", "ADB", "Snips", "Click Points", "Attacks", "Automation", "History", "Report a Bug", "About")
    WINDOW_ALPHA = 0.92

    def __init__(self, master, hidden=False, reusable=False):
        super().__init__(master)
        if hidden:
            self.withdraw()
        self._reusable = reusable
        self._active_page = "Game Screen"
        self.PAGES = tuple(p for p in SettingsWindow.PAGES
                           if not (config.get("hide_snips") and p in ("Snips", "Click Points")))
        self.title("Macrorivai — Settings")
        self.overrideredirect(True)      # no title bar; our own close button instead
        scale = max(0.5, float(ctk.ScalingTracker.get_widget_scaling(self) or 1.0))
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        w = min(880, max(540, int((sw - 24) / scale)))
        h = min(620, max(420, int((sh - 60) / scale)))
        px_w, px_h = int(w * scale), int(h * scale)
        x = max(8, (sw - px_w) // 2)
        y = max(8, min((sh - px_h) // 3, max(8, sh - px_h - 48)))
        self.geometry(f"{w}x{h}+{x}+{y}")
        self.configure(fg_color=CONTENT_BG)
        self.attributes("-alpha", self.WINDOW_ALPHA)
        self.attributes("-topmost", True)  # always on top
        self.bind("<Escape>", lambda e: self.dismiss())
        self._logo = None
        self._thumbs = []  # keep CTkImage refs alive
        self._drag = None

        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self._build_sidebar()
        self.content = ctk.CTkFrame(self, fg_color=CONTENT_BG, corner_radius=0)
        self._root_content = self.content
        self._kept = {}
        self.content.grid(row=0, column=1, sticky="nsew", padx=18, pady=(38, 14))
        self.show_page("Game Screen")
        ctk.CTkButton(self, text="✕", width=30, height=30, corner_radius=15, fg_color="transparent",
                      hover_color=DANGER_HOVER, text_color=MUTED, font=ctk.CTkFont("Segoe UI", 14),
                      command=self.dismiss).place(relx=1.0, x=-8, y=6, anchor="ne")

        # A borderless window has no native title bar. Bind the toplevel so
        # clicks from every descendant reach the same drag handler; controls
        # remain interactive because their widget ancestry is filtered below.
        self.bind("<ButtonPress-1>", self._drag_start, add="+")
        self.bind("<B1-Motion>", self._drag_move, add="+")
        self.bind("<ButtonRelease-1>", self._drag_stop, add="+")

    # ---------- window move (no title bar: drag any non-control surface) ----------
    _DRAG_BLOCKED_WIDGETS = frozenset({
        "Button", "Checkbutton", "Entry", "Listbox", "Menubutton", "OptionMenu",
        "Radiobutton", "Scale", "Scrollbar", "Spinbox", "Text",
        "CTkButton", "CTkCheckBox", "CTkComboBox", "CTkEntry", "CTkOptionMenu",
        "CTkRadioButton", "CTkScrollbar", "CTkSegmentedButton", "CTkSlider",
        "CTkSwitch", "CTkTabview", "CTkTextbox",
    })

    @classmethod
    def _can_drag_from(cls, widget):
        """Labels and blank surfaces move the window; real controls keep their normal drag/click behavior."""
        current = widget
        while current is not None:
            if type(current).__name__ in cls._DRAG_BLOCKED_WIDGETS:
                return False
            current = getattr(current, "master", None)
        return True

    def _drag_start(self, e):
        self._drag = None
        if not self._can_drag_from(e.widget):
            return
        self._drag = (e.x_root - self.winfo_x(), e.y_root - self.winfo_y())

    def _drag_move(self, e):
        if self._drag is None:
            return
        dx, dy = self._drag
        self.geometry(f"+{e.x_root - dx}+{e.y_root - dy}")

    def _drag_stop(self, _e):
        self._drag = None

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
        ctk.CTkLabel(head, text="Macrorivai", text_color=TEXT,
                     font=ctk.CTkFont("Segoe UI", 15, "bold")).pack(side="left", padx=8)

        self.nav = {}
        for name in self.PAGES:
            b = ctk.CTkButton(bar, text=name, anchor="w", height=38, corner_radius=8,
                              fg_color="transparent", hover_color=NAV_HOVER, text_color=TEXT,
                              font=ctk.CTkFont("Segoe UI", 13),
                              command=lambda n=name: self.show_page(n, cached=True))
            b.pack(fill="x", padx=12, pady=2)
            self.nav[name] = b
        foot = ctk.CTkLabel(bar, text="Auto-saved", text_color=MUTED,
                            font=ctk.CTkFont("Segoe UI", 10))
        foot.pack(side="bottom", pady=(4, 10))

    KEEP_PAGES = PAGES

    def dismiss(self):
        """Hide reusable Settings instantly instead of destroying static cached widgets."""
        if getattr(self, "_reusable", False):
            # Drop cached pages that hold live OS/disk/license state so reopening always shows fresh data.
            kept = getattr(self, "_kept", {})
            for page in ("ADB", "Snips", "Click Points", "Attacks", "About"):
                frame = kept.pop(page, None)
                if frame is not None:
                    try:
                        frame.destroy()
                    except tk.TclError:
                        pass
            self.withdraw()
        else:
            self.destroy()

    def present(self):
        """Restore a hidden reusable Settings window and resume active/dynamic updates."""
        self.deiconify()
        self.lift()
        active = getattr(self, "_active_page", None)
        if active == "History":
            self.after_idle(self._resume_history)
        elif active in ("ADB", "Snips", "Click Points", "Attacks", "Report a Bug", "About"):
            self.show_page(active, cached=False)

    def show_page(self, name, cached=False):
        """cached=True (the sidebar): reuse a kept page when there is one. Called from an action (add / delete...)
        the page is built again so it shows the change."""
        self._active_page = name
        self.attributes("-alpha", 1.0 if name == "Report a Bug" else self.WINDOW_ALPHA)
        for n, b in self.nav.items():
            b.configure(fg_color=ACCENT if n == name else "transparent",
                        hover_color=ACCENT_HOVER if n == name else NAV_HOVER,
                        text_color="white" if n == name else TEXT)
        root = self._root_content
        kept = self._kept
        for w in root.winfo_children():
            if w in kept.values():
                w.pack_forget()
            else:
                w.destroy()
        self.update_idletasks()
        if name in kept and not cached:
            kept.pop(name).destroy()
        if name in kept:
            kept[name].pack(fill="both", expand=True)
            self.content = kept[name]
            if name == "History":
                self.after_idle(self._resume_history)
            return
        if name in self.KEEP_PAGES:
            frame = ctk.CTkFrame(root, fg_color="transparent", corner_radius=0)
            frame.pack(fill="both", expand=True)
            kept[name] = frame
            self.content = frame
        else:
            self.content = root
        {"Game Screen": self._page_game_screen, "ADB": self._page_adb, "Snips": self._page_snips,
         "Click Points": self._page_points, "Attacks": self._page_attacks,
         "Automation": self._page_automation, "History": self._page_history, "Report a Bug": self._page_bug_report,
         "About": self._page_about}[name]()

    def _page_bug_report(self):
        import base64
        import io

        ink = "#152637"
        teal = "#087f82"
        teal_hover = "#076c70"
        soft = "#f0f7f7"
        caption = ctk.CTkFont("Segoe UI", 12, "bold")
        heading = ctk.CTkFont("Segoe UI", 15, "bold")
        ctk.CTkLabel(self.content, text="Report a Bug", font=ctk.CTkFont("Segoe UI", 26, "bold"),
                     text_color=ink, anchor="w").pack(fill="x")
        ctk.CTkLabel(self.content, text="Tell us what went wrong and review what you send.", text_color=MUTED,
                     anchor="w").pack(fill="x", pady=(0, 13))

        footer = ctk.CTkFrame(self.content, fg_color="transparent")
        footer.pack(side="bottom", fill="x", pady=(10, 0))
        ctk.CTkFrame(footer, fg_color=BORDER, height=1, corner_radius=0).pack(fill="x", pady=(0, 9))
        actions = ctk.CTkFrame(footer, fg_color="transparent")
        actions.pack(fill="x")
        status = ctk.CTkLabel(footer, text="", text_color=MUTED, justify="left", anchor="w", height=19)
        status.pack(fill="x", pady=(3, 0))

        panel = ctk.CTkScrollableFrame(self.content, fg_color="transparent", corner_radius=0,
                                      scrollbar_button_color="#cbd5df", scrollbar_button_hover_color="#9aabba")
        panel.pack(fill="both", expand=True)
        page = self.content
        columns = ctk.CTkFrame(panel, fg_color="transparent")
        columns.pack(fill="x")

        def card(parent):
            return ctk.CTkFrame(parent, fg_color=CARD_BG, corner_radius=12, border_width=1, border_color=BORDER)

        def title(parent, text):
            ctk.CTkLabel(parent, text=text, text_color=ink, font=heading, anchor="w").pack(fill="x", padx=14, pady=(10, 4))

        details, evidence = card(columns), card(columns)
        preferences = card(panel)
        preferences.pack(fill="x", padx=(0, 3), pady=(10, 0))
        active = [None]
        busy = [False]
        auto_send = tk.BooleanVar(value=config.get("bug_report_auto_send"))
        ctk.CTkSwitch(preferences, text="Auto-send detected reports when the macro stops", variable=auto_send,
                      text_color=ink, progress_color=teal,
                      command=lambda: config.update(bug_report_auto_send=auto_send.get())).pack(anchor="w", padx=14, pady=(10, 0))
        privacy = ctk.CTkLabel(preferences, text="Off by default. Shares the LDPlayer screenshot and diagnostic lines. Sent reports are kept for 30 days.",
                               text_color=MUTED, wraplength=385, justify="left", anchor="w")
        privacy.pack(fill="x", padx=14, pady=(0, 9))

        title(details, "Report details")

        def field_label(text):
            ctk.CTkLabel(details, text=text, text_color=ink, font=caption, anchor="w").pack(fill="x", padx=14)

        field_label("Category")
        category = tk.StringVar(master=details, value="Other")
        choices = ctk.CTkFrame(details, fg_color="transparent")
        choices.pack(fill="x", padx=14, pady=(1, 7))
        choices.grid_columnconfigure((0, 1), weight=1)
        radio_style = dict(variable=category, width=0, height=24, radiobutton_width=16, radiobutton_height=16,
                           fg_color=teal, hover_color=teal_hover, text_color=ink)
        categories = bug_reports.CATEGORIES[:-1]
        for index, name in enumerate(categories):
            ctk.CTkRadioButton(choices, text=name, value=name, **radio_style).grid(
                row=index // 2, column=index % 2, sticky="w", padx=(0, 9), pady=1)

        other_row = ctk.CTkFrame(choices, fg_color="transparent")
        other_row.grid(row=(len(categories) + 1) // 2, column=0, columnspan=2, sticky="ew", pady=(4, 0))
        ctk.CTkRadioButton(other_row, text="Other", value="Other", **radio_style).pack(side="left", padx=(0, 10))
        other_category = ctk.CTkEntry(other_row, width=110, height=28, fg_color="white", text_color=ink,
                                      border_width=1, border_color=BORDER, placeholder_text="Type a category")
        other_category.pack(side="left", fill="x", expand=True)

        def update_other(*_):
            other_category.configure(state="normal" if category.get() == "Other" else "disabled")

        category.trace_add("write", update_other)
        field_label("What happened?  (Optional)")
        description = ctk.CTkTextbox(details, height=82, fg_color="white", text_color=ink, border_width=1,
                                     border_color=BORDER, corner_radius=8, wrap="word")
        description.pack(fill="x", padx=14, pady=(0, 12))

        title(evidence, "Attachments")
        preview_box = ctk.CTkFrame(evidence, fg_color=soft, corner_radius=9, height=120)
        preview_box.pack(fill="x", padx=14, pady=(2, 7))
        empty_preview = ctk.CTkLabel(preview_box, text="No screenshot attached\nYou can send without one.",
                                     text_color=MUTED, justify="center")
        image_preview = ctk.CTkLabel(preview_box, text="")
        image_index = 0
        navigation = ctk.CTkFrame(evidence, fg_color="transparent")
        parts = ctk.CTkFrame(evidence, fg_color="transparent")
        parts.pack(fill="x", padx=14, pady=(0, 5))
        diagnostic_view = ctk.CTkTextbox(evidence, height=92, wrap="word", fg_color="white", text_color=ink,
                                         border_width=1, border_color=BORDER)

        def reflow(width):
            wide = width / page._get_widget_scaling() >= 570
            if getattr(columns, "_report_wide", None) == wide:
                return
            columns._report_wide = wide
            columns.grid_columnconfigure(0, weight=6 if wide else 1)
            columns.grid_columnconfigure(1, weight=5 if wide else 0)
            details.grid(row=0, column=0, sticky="nsew", padx=(0, 10 if wide else 3))
            evidence.grid(row=0 if wide else 1, column=1 if wide else 0, sticky="nsew",
                          padx=(0, 3), pady=(0 if wide else 9, 0))

        columns.bind("<Configure>", lambda event: reflow(event.width))
        # Give the first layout a natural height before Tk reports the available width.
        reflow(self.winfo_width() - 205 * page._get_widget_scaling())

        def wrap_copy(event):
            width = int(event.width / page._get_widget_scaling())
            status.configure(wraplength=max(190, width - 12))
            privacy.configure(wraplength=max(190, width - 44))

        self.content.bind("<Configure>", wrap_copy)

        def show_diagnostics():
            if diagnostic_view.winfo_manager():
                diagnostic_view.pack_forget()
                diagnostics_button.configure(text="View Diagnostics")
                return
            diagnostic_view.configure(state="normal")
            diagnostic_view.delete("1.0", "end")
            draft = active[0]
            lines = draft.get("diagnostics") if draft else bug_reports._recent_diagnostics()
            diagnostic_view.insert("1.0", lines or "No recent diagnostic lines available.")
            diagnostic_view.configure(state="disabled")
            diagnostic_view.pack(fill="x", padx=14, pady=(0, 9), after=parts)
            diagnostics_button.configure(text="Hide Diagnostics")

        def show_image():
            nonlocal image_index
            images = bug_reports.attachments(active[0] or {})
            image_index = min(image_index, max(0, len(images) - 1))
            data = images[image_index] if images else ""
            if images:
                navigation.pack(fill="x", padx=14, pady=(0, 7), after=preview_box)
                image_counter.configure(text=f"{image_index + 1} of {len(images)}")
                previous_image.configure(state="normal" if image_index else "disabled")
                next_image.configure(state="normal" if image_index + 1 < len(images) else "disabled")
            else:
                navigation.pack_forget()
            if data:
                try:
                    with Image.open(io.BytesIO(base64.b64decode(data))) as shot:
                        image = shot.copy()
                    image.thumbnail((225, 116))
                    image_preview.configure(image=ctk.CTkImage(image, size=image.size))
                    empty_preview.place_forget()
                    image_preview.place(relx=0.5, rely=0.5, anchor="center")
                    return
                except (OSError, ValueError):
                    pass
            image_preview.place_forget()
            empty_preview.place(relx=0.5, rely=0.5, anchor="center")

        def move_image(offset):
            nonlocal image_index
            image_index += offset
            show_image()

        def set_images(draft, images):
            draft["screenshot"] = images[0] if images else ""
            draft["extra_screenshots"] = images[1:]

        def remove_image():
            if busy[0]:
                return
            images = bug_reports.attachments(active[0])
            images.pop(image_index)
            set_images(active[0], images)
            show_image()

        def select(draft=None):
            nonlocal image_index
            if busy[0]:
                return
            active[0] = draft
            draft = active[0] or {}
            image_index = 0
            other_category.configure(state="normal")
            other_category.delete(0, "end")
            if draft.get("other_category"):
                other_category.insert(0, draft["other_category"])
            category.set(draft.get("category", "Other"))
            description.delete("1.0", "end")
            description.insert("1.0", draft.get("description", ""))
            diagnostic_view.pack_forget()
            diagnostics_button.configure(text="View Diagnostics")
            show_image()
            message = bug_reports.REASONS.get(draft.get("reason"), "You can retry this unsent report." if draft else "")
            status.configure(text=message, text_color=MUTED)
            show_report_actions(bool(draft))

        def show_report_actions(has_report):
            if has_report:
                discard_button.pack(side="left", before=send_button)
                new_button.pack(side="left", padx=(5, 0), before=send_button)
            else:
                discard_button.pack_forget()
                new_button.pack_forget()

        def open_pending_report():
            pending = bug_reports.drafts()
            select(next((item for item in pending if item["source"] == "Detected"), None)
                   or next(iter(pending), None))

        def run_background(work, done, message):
            if busy[0]:
                return
            busy[0] = True
            status.configure(text=message, text_color=teal)
            send_button.configure(state="disabled")
            answers = queue.Queue()

            def worker():
                try:
                    answers.put((True, work()))
                except Exception as exc:
                    answers.put((False, str(exc) if isinstance(exc, ValueError) else "Could not complete the request. Check your connection and saved drafts."))

            def poll():
                if not panel.winfo_exists():
                    return
                try:
                    ok, value = answers.get_nowait()
                except queue.Empty:
                    self.after(80, poll)
                    return
                busy[0] = False
                send_button.configure(state="normal")
                if ok:
                    done(value)
                else:
                    status.configure(text=value, text_color=DANGER_TEXT)

            threading.Thread(target=worker, daemon=True).start()
            self.after(80, poll)

        def collect():
            old = active[0]
            chosen = category.get()
            other = other_category.get() if chosen == "Other" else ""
            note = description.get("1.0", "end-1c").strip()[:bug_reports.MAX_DESCRIPTION]

            def make():
                result = dict(old) if old else bug_reports.new_draft(chosen, screenshot="")
                result.update(category=chosen, other_category=other, description=note)
                return result
            return make

        def attach_screenshots(load, progress, count=1):
            if busy[0]:
                return
            existing = len(bug_reports.attachments(active[0] or {}))
            if existing + count > bug_reports.MAX_ATTACHMENTS:
                status.configure(text=f"You can attach up to {bug_reports.MAX_ATTACHMENTS} images.", text_color=DANGER_TEXT)
                return
            make = collect()

            def take():
                draft = make()
                screenshots = load()
                if not all(screenshots):
                    raise ValueError("Screenshot unavailable. Try again or choose an image.")
                set_images(draft, bug_reports.attachments(draft) + screenshots)
                return draft

            def done(draft):
                nonlocal image_index
                active[0] = draft
                image_index = existing
                show_image()
                show_report_actions(True)
                status.configure(text="Review the attached images before sending.", text_color=MUTED)

            run_background(take, done, progress)

        def capture():
            attach_screenshots(lambda: [bug_reports.capture_game()], "Capturing the LDPlayer window…")

        def add_images(paths):
            attach_screenshots(lambda: [bug_reports.load_screenshot(path) for path in paths],
                               "Preparing the attachments…", count=len(paths))

        def choose_screenshot():
            if busy[0]:
                return
            paths = filedialog.askopenfilenames(parent=self, title="Choose images",
                                              filetypes=[("Images", "*.png *.jpg *.jpeg *.webp *.bmp")])
            if paths:
                add_images(paths)

        def send():
            make = collect()

            def upload():
                draft = bug_reports.save(make())
                try:
                    return draft, bug_reports.send(draft["id"]), ""
                except (OSError, ValueError) as exc:
                    message = str(exc) if isinstance(exc, ValueError) else "Could not reach support. Your draft is saved."
                    return draft, None, message

            def done(result):
                draft, report_id, message = result
                if report_id:
                    select()
                    status.configure(text=f"Report sent · {report_id[:8]}", text_color=teal)
                else:
                    select(draft)
                    status.configure(text=message, text_color=DANGER_TEXT)

            run_background(upload, done, "Sending report to Macrorivai support…")

        def discard():
            if active[0] and not busy[0]:
                report_id = active[0]["id"]
                run_background(lambda: bug_reports.discard(report_id), lambda _value: open_pending_report(), "Discarding draft…")

        parts.grid_columnconfigure((0, 1), weight=1)
        previous_image = ctk.CTkButton(navigation, text="‹", width=27, height=26, command=lambda: move_image(-1), **GHOST)
        previous_image.pack(side="left")
        image_counter = ctk.CTkLabel(navigation, text_color=MUTED)
        image_counter.pack(side="left", padx=5)
        next_image = ctk.CTkButton(navigation, text="›", width=27, height=26, command=lambda: move_image(1), **GHOST)
        next_image.pack(side="left")
        ctk.CTkButton(navigation, text="Remove", width=66, height=26, command=remove_image, **GHOST).pack(side="right")
        ctk.CTkButton(parts, text="Capture screenshot", command=capture, width=120, height=28,
                      **GHOST).grid(row=0, column=0, sticky="ew", padx=(0, 5))
        ctk.CTkButton(parts, text="Upload images", command=choose_screenshot, width=95, height=28,
                      **GHOST).grid(row=0, column=1, sticky="ew")
        diagnostics_button = ctk.CTkButton(parts, text="View Diagnostics", command=show_diagnostics, width=105, height=28,
                                           fg_color="transparent", text_color=teal, hover_color=soft)
        diagnostics_button.grid(row=1, column=0, columnspan=2, sticky="w", pady=(4, 0))
        discard_button = ctk.CTkButton(actions, text="Discard draft", command=discard, width=100, height=33, **GHOST)
        new_button = ctk.CTkButton(actions, text="New report", command=select, width=74, height=33,
                                   fg_color="transparent", text_color=teal, hover_color=soft)
        send_button = ctk.CTkButton(actions, text="Send Report", command=send, width=132, height=33,
                                    fg_color=teal, hover_color=teal_hover, text_color="white", font=caption)
        send_button.pack(side="right")
        if bind_file_drop(preview_box, add_images, bug_reports.MAX_ATTACHMENTS):
            empty_preview.configure(text="Drop images here\nor choose Upload images")
        open_pending_report()

    def _rows_in_chunks(self, items, make_row, key, size=3):
        """Build list rows a few at a time, so the window keeps answering while a long list is built."""
        gen = getattr(self, "_gen", {})
        self._gen = gen
        gen[key] = gen.get(key, 0) + 1
        mine = gen[key]

        def step(i=0):
            if gen.get(key) != mine:
                return
            try:
                for it in items[i:i + size]:
                    make_row(it)
            except tk.TclError:                   # the page was closed meanwhile
                return
            if i + size < len(items):
                self.after(6, lambda: step(i + size))

        step()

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

    # ---------- page: About ----------
    def _page_about(self):
        self._header("About Macrorivai", "Version, meaning, creator, and per-version update history.")
        sf = ctk.CTkScrollableFrame(self.content, fg_color="transparent",
                                    scrollbar_button_color="#d1d5db", scrollbar_button_hover_color="#b8bec6")
        sf.pack(fill="both", expand=True)

        card = self._card(sf)
        card.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(card, text="Macrorivai", text_color=TEXT,
                     font=ctk.CTkFont("Segoe UI", 22, "bold")).grid(
            row=0, column=0, sticky="w", padx=18, pady=(18, 2))
        ctk.CTkLabel(card, text="Macro Automation Control · Recovery · Real-time Intelligence, Vision, Auto-Deploy & Insights",
                     text_color=MUTED, wraplength=520, justify="left",
                     font=ctk.CTkFont("Segoe UI", 12)).grid(
            row=1, column=0, columnspan=2, sticky="w", padx=18, pady=(0, 16))

        ctk.CTkLabel(card, text="Installed version", text_color=MUTED,
                     font=ctk.CTkFont("Segoe UI", 11)).grid(row=2, column=0, sticky="w", padx=18)
        ctk.CTkLabel(card, text=f"v{app_update.current_version()}", text_color=TEXT,
                     font=ctk.CTkFont("Consolas", 15, "bold")).grid(
            row=3, column=0, sticky="w", padx=18, pady=(0, 14))

        ctk.CTkLabel(card, text="Created by", text_color=MUTED,
                     font=ctk.CTkFont("Segoe UI", 11)).grid(row=4, column=0, sticky="w", padx=18)
        ctk.CTkLabel(card, text="Darwin V.", text_color=TEXT,
                     font=ctk.CTkFont("Segoe UI", 14, "bold")).grid(
            row=5, column=0, sticky="w", padx=18, pady=(0, 18))

        btns = ctk.CTkFrame(card, fg_color="transparent")
        btns.grid(row=2, column=1, rowspan=4, sticky="e", padx=18)
        ctk.CTkButton(btns, text="Check for updates", width=150, fg_color=ACCENT,
                      hover_color=ACCENT_HOVER, command=self._check_for_updates).pack(pady=(0, 6))
        if not config.get("hide_snips"):
            ctk.CTkButton(btns, text="🔄 Restart app", width=150, **GHOST,
                          command=self._restart_app).pack()

        lic_state = licensing.current_state()
        lic_text = (lic_state.plan_summary() if lic_state is not None
                    else ("Development mode (license server not configured)" if not licensing.is_configured()
                          else "Not activated"))
        lic_card = self._card(sf)
        lic_card.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(lic_card, text="Access Code & Plan", text_color=TEXT,
                     font=ctk.CTkFont("Segoe UI", 14, "bold")).grid(
            row=0, column=0, sticky="w", padx=18, pady=(14, 2))
        hwid_short = licensing.machine_hwid()[:18]
        lic_lbl = ctk.CTkLabel(lic_card, text=f"{lic_text}  ·  PC ID: {hwid_short}…",
                               text_color=MUTED, wraplength=410, justify="left",
                               font=ctk.CTkFont("Segoe UI", 12))
        lic_lbl.grid(row=1, column=0, sticky="w", padx=18, pady=(0, 14))
        ctk.CTkButton(lic_card, text="Enter / Switch Code", width=150, **GHOST,
                      command=self._open_license_dialog).grid(
            row=0, column=1, rowspan=2, sticky="e", padx=18)

        if licensing.is_configured() and (licensing.saved_code() or licensing.current_state() is not None):
            lic_q: queue.Queue = queue.Queue()

            def _refresh_lic():
                try:
                    ok, msg, st = licensing._verify_online_or_refresh()
                    summary = st.plan_summary() if (ok and st is not None) else msg
                except Exception:
                    return
                lic_q.put(summary)

            def _poll_lic():
                try:
                    if not self.winfo_exists() or not lic_lbl.winfo_exists():
                        return
                    summary = lic_q.get_nowait()
                    lic_lbl.configure(text=f"{summary}  ·  PC ID: {hwid_short}…")
                    return
                except queue.Empty:
                    pass
                except Exception:
                    return
                try:
                    if self.winfo_exists():
                        self.after(60, _poll_lic)
                except Exception:
                    pass

            threading.Thread(target=_refresh_lic, daemon=True).start()
            self.after(60, _poll_lic)

        meaning_card = self._card(sf)
        ctk.CTkLabel(meaning_card, text="What M-A-C-R-O-R-I-V-A-I stands for", text_color=TEXT,
                     font=ctk.CTkFont("Segoe UI", 14, "bold")).pack(anchor="w", padx=18, pady=(14, 6))
        letters = (
            ("M", "Macro — precision PC automation engine"),
            ("A", "Automation — hands-free loot farming & wall upgrades"),
            ("C", "Control — ADB background & multi-LDPlayer support"),
            ("R", "Recovery — auto-restarts frozen games or emulators"),
            ("O", "Overnight — smart auto-stop triggers & PC shutdown"),
            ("R", "Real-time — live resource HUD & screen status"),
            ("I", "Intelligence — adaptive base skip & upgrade decisions"),
            ("V", "Vision — OpenCV detection & OCR loot reading"),
            ("A", "Auto-Deploy — 4-sides smart surround deployment"),
            ("I", "Insights — detailed session history & analytics"),
        )
        grid = ctk.CTkFrame(meaning_card, fg_color="transparent")
        grid.pack(fill="x", padx=18, pady=(0, 14))
        grid.grid_columnconfigure(1, weight=1)
        for idx, (ch, desc) in enumerate(letters):
            ctk.CTkLabel(grid, text=ch, width=24, text_color=ACCENT,
                         font=ctk.CTkFont("Consolas", 13, "bold")).grid(row=idx, column=0, sticky="nw", pady=1)
            ctk.CTkLabel(grid, text=desc, text_color=MUTED, anchor="w",
                         font=ctk.CTkFont("Segoe UI", 11)).grid(row=idx, column=1, sticky="w", padx=(6, 0), pady=1)

        info = self._card(sf)
        ctk.CTkLabel(info, text="Updates are optional", text_color=TEXT,
                     font=ctk.CTkFont("Segoe UI", 14, "bold")).pack(anchor="w", padx=18, pady=(14, 2))
        ctk.CTkLabel(info,
                     text="Macrorivai checks in the background after opening. It asks before downloading and "
                          "again before installing. Downloaded installers are verified using their size and SHA-256.",
                     text_color=MUTED, wraplength=570, justify="left",
                     font=ctk.CTkFont("Segoe UI", 11)).pack(anchor="w", padx=18, pady=(0, 14))

        ctk.CTkLabel(sf, text="Updates by version", text_color=TEXT,
                     font=ctk.CTkFont("Segoe UI", 15, "bold")).pack(anchor="w", pady=(8, 6))

        def make_ver_card(entry):
            ver_card = self._card(sf)
            head = ctk.CTkFrame(ver_card, fg_color="transparent")
            head.pack(fill="x", padx=18, pady=(14, 4))
            ctk.CTkLabel(head, text=f"v{entry['version']}", text_color=TEXT,
                         font=ctk.CTkFont("Consolas", 14, "bold")).pack(side="left")
            if entry.get("date"):
                ctk.CTkLabel(head, text=entry["date"], text_color=MUTED,
                             font=ctk.CTkFont("Segoe UI", 11)).pack(side="left", padx=(10, 0))
            status = entry.get("status")
            if status in ("installed", "available"):
                badge_bg = "#dcfce7" if status == "installed" else "#e0f2fe"
                badge_fg = "#166534" if status == "installed" else "#0369a1"
                badge_txt = "Installed" if status == "installed" else "Update available"
                ctk.CTkLabel(head, text=badge_txt, fg_color=badge_bg, text_color=badge_fg,
                             corner_radius=8, padx=8, pady=2,
                             font=ctk.CTkFont("Segoe UI", 10, "bold")).pack(side="right")
            ctk.CTkLabel(ver_card, text=entry["notes"], text_color=MUTED, wraplength=560,
                         justify="left", anchor="w",
                         font=ctk.CTkFont("Segoe UI", 11)).pack(anchor="w", padx=18, pady=(0, 14))

        self._rows_in_chunks(app_update.version_history(), make_ver_card, "about", size=2)

    def _restart_app(self):
        fn = getattr(self.master, "_restart_app", None)
        if callable(fn):
            fn()
        else:
            messagebox.showinfo("Macrorivai", "Restart is available from the Floating Controller.", parent=self)

    def _check_for_updates(self):
        manager = getattr(self.master, "_update_manager", None)
        if manager is None:
            messagebox.showinfo("Macrorivai update", "Update checks are handled by the main Macrorivai chathead.",
                                parent=self)
            return
        manager.check_async(manual=True)

    def _open_license_dialog(self):
        dlg = LicenseDialog(self, allow_cancel=True)
        self.wait_window(dlg)
        if dlg.activated_state is not None:
            self.show_page("About")

    # ---------- page: Game Screen ----------
    def _page_game_screen(self):
        self._header("Game Screen", "Where the LDPlayer game sits on your screen.")
        sf = ctk.CTkScrollableFrame(self.content, fg_color="transparent",
                                    scrollbar_button_color="#d1d5db", scrollbar_button_hover_color="#b8bec6")
        sf.pack(fill="both", expand=True)                  # the page has many cards: scroll instead of cutting them off
        card = self._card(sf)
        card.grid_columnconfigure(0, weight=1)
        r = config.get("game_region")
        ctk.CTkLabel(card, text="Area Screen", text_color=TEXT, font=ctk.CTkFont("Segoe UI", 14, "bold")).grid(
            row=0, column=0, sticky="w", padx=16, pady=(14, 2))
        txt = f"{r[2]} × {r[3]}  at  ({r[0]}, {r[1]})" if r else "Not set yet"
        ctk.CTkLabel(card, text=txt, text_color=TEXT if r else MUTED,
                     font=ctk.CTkFont("Consolas", 13)).grid(row=1, column=0, sticky="w", padx=16, pady=(0, 14))
        btns = ctk.CTkFrame(card, fg_color="transparent")
        btns.grid(row=0, column=1, rowspan=2, sticky="e", padx=16)
        ctk.CTkButton(btns, text="Detect", width=100, fg_color=ACCENT, hover_color=ACCENT_HOVER,
                      command=self.detect).pack(side="left", padx=4)
        if r:
            self._danger_btn(btns, "Clear", self.clear_region, width=80).pack(side="left", padx=4)
        ctk.CTkLabel(sf, text="Tip: Detect again after moving or resizing the LDPlayer window.",
                     text_color=MUTED, font=ctk.CTkFont("Segoe UI", 11)).pack(anchor="w", pady=(0, 14))
        if not config.INSTANCE:
            self._switch_card("System monitor", "A small card on the screen: CPU, RAM, GPU, temperature and what "
                              "the bots and LDPlayers use. Drag to move, double-click to fold, scroll to change the "
                              "see-through, right-click to pin it on top or close.",
                              "monitor_on", sf)
        self._switch_card("Save video on every stop", "Normally the last 5 minutes are saved only when the bot stops "
                          "because of an error (or when you press Ctrl+Shift+R). Turn this on to save it also "
                          "when the bot stops by itself, e.g. loot reached or storage full.", "save_video_any_stop", sf)
        self._switch_card("Close LDPlayer when the bot stops", "When the bot stops by itself (loot reached, storage "
                          "full, time limit or an error) its own LDPlayer is closed - only that one, other LDPlayers "
                          "keep running. Not when you stop the bot yourself. Needs background mode (ADB).",
                          "close_ld_on_stop", sf)
        self._switch_card("Fast forward", "Taps the 1x speed button once in every battle, so it plays at 2x.",
                          "fast_forward", sf)
        self._stalled_battle_card(sf)
        self._sounds_card(sf)

    def _switch_card(self, title, text, key, parent=None):
        card = self._card(parent)
        card.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(card, text=title, text_color=TEXT, font=ctk.CTkFont("Segoe UI", 14, "bold")).grid(
            row=0, column=0, sticky="w", padx=16, pady=(14, 0))
        ctk.CTkLabel(card, text=text, text_color=MUTED, wraplength=430, justify="left",
                     font=ctk.CTkFont("Segoe UI", 11)).grid(row=1, column=0, sticky="w", padx=16, pady=(0, 14))
        on = tk.BooleanVar(value=bool(config.get(key)))
        ctk.CTkSwitch(card, text="", variable=on, progress_color=ACCENT, width=46,
                      command=lambda: config.update(**{key: bool(on.get())})).grid(row=0, column=1, rowspan=2, padx=14)

    def _stalled_battle_card(self, parent=None):
        card = self._card(parent)
        card.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(card, text="End stalled battle", text_color=TEXT,
                     font=ctk.CTkFont("Segoe UI", 14, "bold")).grid(
            row=0, column=0, sticky="w", padx=16, pady=(14, 0))
        ctk.CTkLabel(card,
                     text="Automatically surrenders when a valid destruction percentage does not change for the "
                          "configured seconds (default 12s). A failed percentage scan does not trigger it.",
                     text_color=MUTED, wraplength=430, justify="left",
                     font=ctk.CTkFont("Segoe UI", 11)).grid(row=1, column=0, sticky="w", padx=16, pady=(0, 8))
        on = tk.BooleanVar(value=bool(config.get("end_stalled_battle")))
        ctk.CTkSwitch(card, text="", variable=on, progress_color=ACCENT, width=46,
                      command=lambda: config.update(end_stalled_battle=bool(on.get()))).grid(
            row=0, column=1, rowspan=2, padx=14)
        srow = ctk.CTkFrame(card, fg_color="transparent")
        srow.grid(row=2, column=0, columnspan=2, sticky="ew", padx=16, pady=(0, 14))
        ctk.CTkLabel(srow, text="Stall timeout (seconds):", text_color=TEXT,
                     font=ctk.CTkFont("Segoe UI", 12)).pack(side="left")
        entry = ctk.CTkEntry(srow, width=56, height=26, justify="right", fg_color="white",
                             border_color="#d1d5db", text_color=TEXT)
        entry.insert(0, str(int(config.get("stalled_battle_seconds") or 12)))
        entry.pack(side="left", padx=(8, 0))

        def save_secs(_ev=None):
            try:
                val = int(float(entry.get().strip()))
            except ValueError:
                return
            if 5 <= val <= 120:
                config.update(stalled_battle_seconds=val)

        entry.bind("<KeyRelease>", save_secs)

    def _page_adb(self):
        self._header("ADB", "Background mode and more LDPlayers at the same time.")
        sf = ctk.CTkScrollableFrame(self.content, fg_color="transparent",
                                    scrollbar_button_color="#d1d5db", scrollbar_button_hover_color="#b8bec6")
        sf.pack(fill="both", expand=True)
        self._adb_card(sf)
        if not config.INSTANCE:                    # the extra bots are started from the main app only
            self._multi_card(sf)

    def _sounds_card(self, parent=None):
        card = self._card(parent)
        card.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(card, text="Sounds", text_color=TEXT, font=ctk.CTkFont("Segoe UI", 14, "bold")).grid(
            row=0, column=0, sticky="w", padx=16, pady=(14, 0))
        ctk.CTkLabel(card, text="Beeps when a target is found, a recording is saved or you stop the bot with Shift+Esc.",
                     text_color=MUTED, wraplength=430, justify="left",
                     font=ctk.CTkFont("Segoe UI", 11)).grid(row=1, column=0, sticky="w", padx=16, pady=(0, 14))
        on = tk.BooleanVar(value=bool(config.get("sounds")))
        ctk.CTkSwitch(card, text="", variable=on, progress_color=ACCENT, width=46,
                      command=lambda: config.update(sounds=bool(on.get()))).grid(row=0, column=1, rowspan=2, padx=14)

    def _multi_card(self, parent=None):
        """More LDPlayers at once: one isolated bot process per LDPlayer."""
        card = self._card(parent)
        card.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(card, text="More LDPlayers at the same time", text_color=TEXT,
                     font=ctk.CTkFont("Segoe UI", 14, "bold")).grid(row=0, column=0, sticky="w", padx=16, pady=(14, 0))
        refresh_btn = ctk.CTkButton(card, text="Refresh", width=86, height=26, font=ctk.CTkFont("Segoe UI", 11), **GHOST)
        refresh_btn.grid(row=0, column=1, padx=14, pady=(14, 0))

        def _refresh_devices():
            refresh_btn.configure(state="disabled", text="Refreshing...")
            done_flag = [False]

            def work():
                try:
                    launcher.list_instances()
                finally:
                    done_flag[0] = True

            def poll():
                try:
                    if not self.winfo_exists():
                        return
                except tk.TclError:
                    return
                if not done_flag[0]:
                    self.after(80, poll)
                    return
                self.show_page("ADB")

            threading.Thread(target=work, daemon=True).start()
            self.after(80, poll)

        refresh_btn.configure(command=_refresh_devices)
        ctk.CTkLabel(card, text="Every LDPlayer gets its own bot with its own settings, loot targets, log and history. "
                                "Open an LDPlayer and press Open bot, or use Open LD + Bot to start both in one click. "
                                "Snips and click points are shared with this app.",
                     text_color=MUTED, wraplength=520, justify="left",
                     font=ctk.CTkFont("Segoe UI", 11)).grid(row=1, column=0, columnspan=2, sticky="w", padx=16)
        rows = ctk.CTkFrame(card, fg_color="transparent")
        rows.grid(row=2, column=0, columnspan=2, sticky="ew", padx=12, pady=(8, 12))
        rows.grid_columnconfigure(1, weight=1)
        found = launcher.cached_instances()
        if not found:
            ctk.CTkLabel(rows, text="No LDPlayer found (ldconsole.exe next to adb.exe).", text_color=MUTED,
                         font=ctk.CTkFont("Segoe UI", 11)).grid(row=0, column=0, columnspan=3, sticky="w", padx=4)
        for r, info in enumerate(found):
            ctk.CTkLabel(rows, text="●", width=18, text_color="#3ddc84" if info["running"] else "#c5cad1",
                         font=ctk.CTkFont("Segoe UI", 12)).grid(row=r, column=0, pady=3)
            ctk.CTkLabel(rows, text=f"{info['name']}   ", text_color=TEXT, anchor="w",
                         font=ctk.CTkFont("Segoe UI", 12, "bold")).grid(row=r, column=1, sticky="w")
            ctk.CTkLabel(rows, text=info["serial"] + ("" if info["running"] else "  ·  not running"),
                         text_color=MUTED, anchor="w", font=ctk.CTkFont("Consolas", 10)).grid(row=r, column=2, padx=8)
            bot_open = launcher.is_running(config._safe(info["serial"]))
            if info["main"]:
                ctk.CTkLabel(rows, text="This bot", text_color=ACCENT, width=90,
                             font=ctk.CTkFont("Segoe UI", 11, "bold")).grid(row=r, column=3, padx=4)
            elif bot_open:
                ctk.CTkLabel(rows, text="✓ Bot open", text_color=ACCENT, width=90,
                             font=ctk.CTkFont("Segoe UI", 11, "bold")).grid(row=r, column=3, padx=4)
            elif info["running"]:
                ctk.CTkButton(rows, text="Open bot", width=90, height=26, fg_color=ACCENT, hover_color=ACCENT_HOVER,
                              font=ctk.CTkFont("Segoe UI", 11, "bold"),
                              command=lambda i=info: self._open_bot(i)).grid(row=r, column=3, padx=4)
            else:
                ctk.CTkButton(rows, text="Open LDPlayer", width=102, height=26, **GHOST,
                              font=ctk.CTkFont("Segoe UI", 11, "bold"),
                              command=lambda i=info: self._open_ldplayer(i)).grid(row=r, column=3, padx=4)
                ld_bot_btn = ctk.CTkButton(rows, text="Open LD + Bot", width=110, height=26,
                                           fg_color=ACCENT, hover_color=ACCENT_HOVER,
                                           font=ctk.CTkFont("Segoe UI", 11, "bold"))
                ld_bot_btn.configure(command=lambda i=info, b=ld_bot_btn: self._open_ld_and_bot(i, b))
                ld_bot_btn.grid(row=r, column=4, padx=4)
            if info["running"] and not info["main"] and not config.INSTANCE and not bot_open:
                ctk.CTkButton(rows, text="Use for this bot", width=110, height=26, fg_color="transparent",
                              border_width=1, border_color=ACCENT, text_color=ACCENT, hover_color="#e6f7f7",
                              font=ctk.CTkFont("Segoe UI", 11, "bold"),
                              command=lambda i=info: self._use_for_main(i)).grid(row=r, column=4, padx=4)

    def _use_for_main(self, info):
        """This app's own bot (the round logo) works on that LDPlayer from the next Start."""
        config.update(device=info["serial"], device_chosen=True)
        messagebox.showinfo("This bot", f"This bot now works on {info['name']} ({info['serial']}).\n"
                            "It takes effect the next time you press Start.", parent=self)
        self.show_page("ADB")

    def _open_bot(self, info):
        problem = launcher.start(info, info["index"])
        if problem:
            messagebox.showwarning("Open bot", problem, parent=self)
        self.after(2500, lambda: self.winfo_exists() and self.show_page("ADB"))

    def _open_ldplayer(self, info):
        problem = launcher.launch_instance(info)
        if problem:
            messagebox.showwarning("Open LDPlayer", problem, parent=self)
            return
        self.after(2500, lambda: self.winfo_exists() and self.show_page("ADB"))

    def _open_ld_and_bot(self, info, btn=None):
        problem = launcher.launch_instance(info)
        if problem:
            messagebox.showwarning("Open LD + Bot", problem, parent=self)
            return
        if btn is not None:
            try:
                btn.configure(state="disabled", text="Starting LD...")
            except tk.TclError:
                pass
        result = [None]
        done = [False]

        def work():
            try:
                deadline = time.time() + 75.0
                while time.time() < deadline:
                    if launcher.adb_ready(info["serial"]):
                        break
                    time.sleep(1.5)
                launcher.list_instances()
                result[0] = launcher.start(info, info["index"])
            finally:
                done[0] = True

        def poll():
            try:
                if not self.winfo_exists():
                    return
            except tk.TclError:
                return
            if not done[0]:
                self.after(300, poll)
                return
            if result[0]:
                messagebox.showwarning("Open LD + Bot", result[0], parent=self)
            self.show_page("ADB")

        threading.Thread(target=work, daemon=True).start()
        self.after(300, poll)

    def _adb_card(self, parent=None):
        """Background mode: the bot sees and touches the game over ADB, so LDPlayer can be covered."""
        card = self._card(parent)
        card.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(card, text="Background mode (ADB)", text_color=TEXT,
                     font=ctk.CTkFont("Segoe UI", 14, "bold")).grid(row=0, column=0, sticky="w", padx=16, pady=(14, 0))
        ctk.CTkLabel(card, text="The bot looks at the game and touches it through ADB, so LDPlayer can be covered "
                                "or minimized and you can keep using the PC (and the mouse).",
                     text_color=MUTED, wraplength=430, justify="left",
                     font=ctk.CTkFont("Segoe UI", 11)).grid(row=1, column=0, sticky="w", padx=16)
        on = tk.BooleanVar(value=bool(config.get("adb_mode")))
        ctk.CTkSwitch(card, text="", variable=on, progress_color=ACCENT, width=46,
                      command=lambda: config.update(adb_mode=bool(on.get()))).grid(row=0, column=1, rowspan=2, padx=14)
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.grid(row=2, column=0, columnspan=2, sticky="ew", padx=16, pady=(8, 14))
        status = ctk.CTkLabel(row, text="Press Check to test the connection.", text_color=MUTED,
                              wraplength=330, justify="left", font=ctk.CTkFont("Segoe UI", 11))
        button = ctk.CTkButton(row, text="Check", width=80, height=28, fg_color=ACCENT, hover_color=ACCENT_HOVER)
        button.pack(side="right")
        status.pack(side="left", fill="x", expand=True)

        def check():
            button.configure(state="disabled")
            status.configure(text="Checking...", text_color=MUTED)
            result = {}

            def work():
                result["r"] = device.check()

            def poll():                      # the worker never touches the UI: look for its answer from here
                if "r" not in result:
                    self.after(150, poll)
                    return
                ok, text = result["r"]
                status.configure(text=("✓ " if ok else "✗ ") + text, text_color=ACCENT if ok else DANGER_TEXT)
                button.configure(state="normal")

            threading.Thread(target=work, daemon=True).start()
            poll()

        button.configure(command=check)

    def detect(self):
        region = screen.detect_game_region()
        if not region:
            messagebox.showwarning("Detect Area Screen",
                                   "LDPlayer not found.\nOpen it (not minimized) and try again.",
                                   parent=self)
            return
        AreaConfirmOverlay(self, region, self._save_region)

    def _save_region(self, region):
        config.update(game_region=region)
        self.show_page("Game Screen")

    def clear_region(self):
        if messagebox.askyesno("Clear area", "Clear the saved area screen?", parent=self):
            config.update(game_region=None)
            self.show_page("Game Screen")

    # ---------- page: Snips (CRUD) ----------
    def _page_snips(self):
        top = ctk.CTkFrame(self.content, fg_color="transparent")
        top.pack(fill="x")
        left = ctk.CTkFrame(top, fg_color="transparent")
        left.pack(side="left", fill="x", expand=True)
        ctk.CTkLabel(left, text="Snips", text_color=TEXT, font=ctk.CTkFont("Segoe UI", 18, "bold")).pack(anchor="w")
        ctk.CTkLabel(left, text="Images the bot looks for on screen (relative to the game area).",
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
        self._thumbs_snip = []
        q = self.search.get().strip().lower()
        # newest first (saved in the order they were made)
        items = [(n, i) for n, i in reversed(list(snips.load_all().items())) if q in n.lower()]
        if not items:
            ctk.CTkLabel(self.snip_list, text="No snips yet. Click '+ New Snip' to add one." if not q
                         else "No matches.", text_color=MUTED).pack(pady=30)
            return
        self._rows_in_chunks(items, lambda it: self._snip_row(*it), "snips")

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
                self._thumbs_snip.append(thumb)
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
            messagebox.showwarning("Snip", "Detect the Area Screen first (Game Screen page).", parent=self)
            return
        self._hide_for_capture()  # our own windows must not be in the screenshot
        self.after(250, lambda: SnipOverlay(self, region, lambda img, box: self._snip_done(img, box, name),
                                            on_close=self._restore_windows))

    def _add_image_menu(self, name, button):
        """+ Image: same area as the first image (instant), or draw a new area."""
        menu = tk.Menu(self, tearoff=0, font=("Segoe UI", 10), bg="white", fg=TEXT,
                       activebackground=ACCENT, activeforeground="white", bd=0)
        menu.add_command(label="  Same area (auto)", command=lambda: self.add_same_area(name))
        menu.add_command(label="  New snip (drag)", command=lambda: self.snip(name))
        menu.tk_popup(button.winfo_rootx(), button.winfo_rooty() + button.winfo_height())

    # Create (one more image of an existing snip): auto-capture the same area, no dragging
    def add_same_area(self, name):
        region = config.get("game_region")
        info = snips.load_all().get(name)
        if not region or not info:
            messagebox.showwarning("Snip", "Detect the Area Screen first (Game Screen page).", parent=self)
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
            name = self._ask_name("New Snip", "Snip name (e.g. attack_button):")
            if not name:
                return
            if name in snips.load_all() and not messagebox.askyesno(
                    "Snip", f"'{name}' already exists. Add this as another image of '{name}'?", parent=self):
                return
        snips.add_image(name, img, box, config.get("game_region"))
        self.show_page("Snips")

    # Read (verify on screen): outlines every image's spot
    def preview_snip(self, name):
        region = config.get("game_region")
        info = snips.load_all().get(name)
        if not region or not info:
            messagebox.showwarning("Preview", "An Area Screen is needed to preview.", parent=self)
            return
        for i, im in enumerate(info["images"], 1):
            FlashBox(self, snips.to_screen(im["rel"], region), f"{name} #{i}")

    # Delete one image
    def remove_snip_image(self, name, index):
        info = snips.load_all().get(name)
        if not info:
            return
        last = len(info["images"]) == 1
        msg = (f"This is the last image of '{name}'. The snip itself will be deleted too. Continue?" if last
               else f"Remove image #{index + 1} of '{name}'?")
        if messagebox.askyesno("Remove image", msg, parent=self):
            snips.remove_image(name, index)
            if last:
                points.relink_snip(name, None)
            self._fill_snip_list()

    # Update (name)
    def rename_snip(self, name):
        new = self._ask_name("Rename", f"New name for '{name}':", initial=name)
        if not new or new == name:
            return
        if not snips.rename(name, new):
            messagebox.showwarning("Rename", f"'{new}' already exists.", parent=self)
            return
        points.relink_snip(name, new)
        self._fill_snip_list()

    # Delete
    def delete_snip(self, name):
        if messagebox.askyesno("Delete snip", f"Delete '{name}'?\nAll of its images will be deleted too.", parent=self):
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

    # ---------- page: Automation (optional helpers outside the recorded attack) ----------
    def _page_automation(self):
        self._header("Automation", "Optional helpers that run after deployments and battles.")
        sf = ctk.CTkScrollableFrame(self.content, fg_color="transparent",
                                    scrollbar_button_color="#d1d5db", scrollbar_button_hover_color="#b8bec6")
        sf.pack(fill="both", expand=True)
        self._leftovers_card(sf)
        self._treasure_card(sf)

    def _treasure_card(self, parent=None):
        card = self._card(parent)
        card.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(card, text="Treasure Hunt", text_color=TEXT,
                     font=ctk.CTkFont("Segoe UI", 14, "bold")).grid(row=0, column=0, sticky="w", padx=14, pady=(12, 0))
        ctk.CTkLabel(card, text="After a battle with a chest: Claim Reward, taps the chest, Continue. Works while "
                                "the event runs and does nothing when it is over.", text_color=MUTED, wraplength=430,
                     justify="left", font=ctk.CTkFont("Segoe UI", 11)).grid(row=1, column=0, sticky="w", padx=14)
        on = tk.BooleanVar(value=bool(config.get("treasure_enabled")))
        ctk.CTkSwitch(card, text="", variable=on, progress_color=ACCENT, width=46,
                      command=lambda: config.update(treasure_enabled=bool(on.get()))).grid(
            row=0, column=1, rowspan=2, padx=14)
        have = snips.load_all()
        missing = [n for n in ("Treasure_claim", "Treasure_continue") if n not in have]
        ctk.CTkLabel(card, text="✓ snips found (Treasure_claim, Treasure_continue)" if not missing
                     else f"Missing snip: {', '.join(missing)}",
                     text_color=ACCENT if not missing else DANGER_TEXT, font=ctk.CTkFont("Segoe UI", 11)).grid(
            row=2, column=0, columnspan=2, sticky="w", padx=14, pady=(4, 12))

    def _leftovers_card(self, parent=None):
        card = self._card(parent)
        card.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(card, text="Leftover troop deployment", text_color=TEXT,
                     font=ctk.CTkFont("Segoe UI", 14, "bold")).grid(row=0, column=0, sticky="w", padx=14, pady=(12, 0))
        ctk.CTkLabel(card, text="Controlled by 'Event troops / Deploy leftover troops' in Play. After the recording, "
                                "only remaining top xN troop cards before the heroes are deployed. Siege, heroes, "
                                "spells, and everything to their right stay untouched.",
                     text_color=MUTED, wraplength=430,
                     justify="left", font=ctk.CTkFont("Segoe UI", 11)).grid(row=1, column=0, sticky="w", padx=14)
        ok = "troop_bar" in snips.load_all()
        ctk.CTkLabel(card, text="✓ troop_bar snip found" if ok else "Missing snip: troop_bar (the whole troop bar)",
                     text_color=ACCENT if ok else DANGER_TEXT, font=ctk.CTkFont("Segoe UI", 11)).grid(
            row=2, column=0, columnspan=2, sticky="w", padx=14, pady=(4, 0))

        # deploy path: one fast press-and-drag, repeated until the card is empty
        prow = ctk.CTkFrame(card, fg_color="transparent")
        prow.grid(row=3, column=0, columnspan=2, sticky="ew", padx=14, pady=(8, 2))
        has = bool(config.get("leftovers_path"))
        ctk.CTkLabel(prow, text="Deploy path:", text_color=TEXT, font=ctk.CTkFont("Segoe UI", 12)).pack(side="left")
        ctk.CTkLabel(prow, text="recorded ✓" if has else "none (holds on one spot)",
                     text_color=ACCENT if has else MUTED, font=ctk.CTkFont("Segoe UI", 11)).pack(side="left", padx=6)
        small = {"width": 62, "height": 26, "font": ctk.CTkFont("Segoe UI", 11)}
        if has:
            self._danger_btn(prow, "Clear", self.clear_deploy_path, **small).pack(side="right", padx=2)
            ctk.CTkButton(prow, text="Preview", command=self.preview_deploy_path, **small, **GHOST).pack(
                side="right", padx=2)
        ctk.CTkButton(prow, text="Record", command=self.record_deploy_path, fg_color=ACCENT,
                      hover_color=ACCENT_HOVER, **small).pack(side="right", padx=2)

        srow = ctk.CTkFrame(card, fg_color="transparent")
        srow.grid(row=4, column=0, columnspan=2, sticky="ew", padx=14, pady=(4, 12))
        for label, key, conv in (("Seconds per drag", "leftovers_drag_sec", float),
                                 ("Max drags per card", "leftovers_repeats", int)):
            ctk.CTkLabel(srow, text=label, text_color=TEXT, font=ctk.CTkFont("Segoe UI", 12)).pack(side="left")
            e = ctk.CTkEntry(srow, width=52, height=26, justify="right", fg_color="white",
                             border_color="#d1d5db", text_color=TEXT)
            e.insert(0, str(config.get(key)))
            e.pack(side="left", padx=(6, 16))

            def save(ev, e=e, key=key, conv=conv):
                try:
                    v = conv(e.get())
                except ValueError:
                    return
                if v > 0:
                    config.update(**{key: v})
            e.bind("<KeyRelease>", save)

    def record_deploy_path(self):
        region = config.get("game_region")
        if not region:
            messagebox.showwarning("Deploy path", "Detect the Area Screen first (Game Screen page).", parent=self)
            return
        self._hide_for_capture()
        gx, gy, gw, gh = region

        def done(pts):
            rel = [[round((x - gx) / gw, 5), round((y - gy) / gh, 5)] for x, y in pts]
            config.update(leftovers_path=rel, leftovers_points_mode=False)
            self.show_page("Automation")

        self.after(250, lambda: PathOverlay(self, region, done, on_close=self._restore_windows))

    def preview_deploy_path(self):
        from .. import leftovers
        pts = leftovers.path_screen()
        if pts:
            FlashPath(self, pts)

    def clear_deploy_path(self):
        if messagebox.askyesno("Deploy path", "Remove the recorded deploy path?", parent=self):
            config.update(leftovers_path=None)
            self.show_page("Automation")

    # ---------- page: History (live numbers on top, the story of every session below) ----------
    TILES = (("Running time", "⏱"), ("Attacks", "⚔"), ("Walls upgraded", "▦"), ("Spent on walls", "◎"))
    TAG_COLORS = {"⚔": "#0e9696", "💥": "#d9730d", "📈": "#16a34a", "🛑": "#dc2626", "⚠": "#b45309",
                  "💎": "#7c3aed", "🧱": "#92400e", "🏡": "#2563eb", "🧹": "#6b7280", "⏸": "#b45309",
                  "▶": "#16a34a", "🔌": "#dc2626", "🔍": "#2563eb"}

    def _page_history(self):
        from .. import history as status_log, log as app_log
        top = ctk.CTkFrame(self.content, fg_color="transparent")
        top.pack(fill="x")
        left = ctk.CTkFrame(top, fg_color="transparent")
        left.pack(side="left", fill="x", expand=True)
        ctk.CTkLabel(left, text="History", text_color=TEXT, font=ctk.CTkFont("Segoe UI", 18, "bold")).pack(anchor="w")
        self._stats_state = ctk.CTkLabel(left, text="", text_color=MUTED, font=ctk.CTkFont("Segoe UI", 12))
        self._stats_state.pack(anchor="w", pady=(2, 0))
        small = {"width": 62, "height": 28, "font": ctk.CTkFont("Segoe UI", 11)}
        view = getattr(self, "_history_view", None)
        if view is None:
            view = "session" if getattr(self, "_history_full", False) else "summary"
            self._history_view = view
        target_file = app_log.LOG_FILE if view == "app" else status_log.LOG_FILE
        self._danger_btn(top, "Clear", lambda p=target_file: self._clear_log_file(p), **small).pack(side="right", padx=2)
        ctk.CTkButton(top, text="Open file", command=lambda p=target_file: self._open_log_file(p), **small, **GHOST).pack(
            side="right", padx=2)
        for v_id, v_label in (("app", "App log"), ("session", "Full log"), ("summary", "Summary")):
            active_btn = (view == v_id)
            btn_kw = ({"fg_color": ACCENT, "hover_color": ACCENT_HOVER, "text_color": "white"}
                      if active_btn else dict(GHOST))
            ctk.CTkButton(
                top, text=v_label, width=72, height=28,
                font=ctk.CTkFont("Segoe UI", 11, "bold" if active_btn else "normal"),
                command=lambda v=v_id: self._set_history_view(v), **btn_kw,
            ).pack(side="right", padx=2)

        # live numbers of the current / last run
        tiles = ctk.CTkFrame(self.content, fg_color="transparent")
        tiles.pack(fill="x", pady=(12, 0))
        self._tiles = {}
        for i, (title, icon) in enumerate(self.TILES):
            tiles.grid_columnconfigure(i, weight=1, uniform="tile")
            t = ctk.CTkFrame(tiles, fg_color=CARD_BG, corner_radius=10, border_width=1, border_color=BORDER)
            t.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 4, 0 if i == 3 else 4))
            ctk.CTkLabel(t, text=f"{icon}  {title}", text_color=MUTED, anchor="w",
                         font=ctk.CTkFont("Segoe UI", 10)).pack(fill="x", padx=10, pady=(6, 0))
            value = ctk.CTkLabel(t, text="-", text_color=TEXT, anchor="w", font=ctk.CTkFont("Segoe UI", 17, "bold"))
            value.pack(fill="x", padx=10)
            sub = ctk.CTkLabel(t, text="", text_color=MUTED, anchor="w", font=ctk.CTkFont("Segoe UI", 10))
            sub.pack(fill="x", padx=10, pady=(0, 6))
            self._tiles[i] = (value, sub)

        if view == "summary":                                   # everything fits: nothing to scroll
            self._history_summary(status_log)
            self.after_idle(self._refresh_stats)
            return
        box = ctk.CTkTextbox(self.content, fg_color="white", border_width=1, border_color=BORDER, text_color=TEXT,
                             font=ctk.CTkFont("Consolas", 11), wrap="word", activate_scrollbars=True)
        box.pack(fill="both", expand=True, pady=(10, 0))
        tb = box._textbox
        tb.configure(tabs=("96", "236", "366", "496", "626", "756"))
        tb.tag_configure("time", foreground="#9ca3af")
        tb.tag_configure("day", foreground="#0e9696", font=("Consolas", 12, "bold"))
        tb.tag_configure("panel", background="#f1f4f7")
        tb.tag_configure("gap", font=("Consolas", 4))
        tb.tag_configure("sect", foreground="#0e7c7c", font=("Consolas", 11, "bold"), spacing1=6)
        tb.tag_configure("started", background="#dff5e8", foreground="#15803d", font=("Consolas", 11, "bold"))
        tb.tag_configure("report", background="#dcf3f3", foreground="#0e7c7c", font=("Consolas", 11, "bold"))
        tb.tag_configure("wall", background="#f8e9da", foreground="#92400e", font=("Consolas", 11, "bold"))
        tb.tag_configure("head", background="#e8ecf0", font=("Consolas", 11, "bold"))
        for icon, color in self.TAG_COLORS.items():
            tb.tag_configure(f"ev{icon}", foreground=color, font=("Consolas", 11, "bold"))
        self._log_box = box
        self._log_size = -1
        self._log_offset = 0
        self._log_kind = None
        self._log_filled = False
        self._log_empty_placeholder = False
        self._log_source = target_file
        self.after_idle(lambda: self._refresh_log(status_log))
        self.after_idle(self._refresh_stats)

    def _resume_history(self):
        from .. import history as status_log
        if getattr(self, "_active_page", None) != "History" or not self.winfo_viewable():
            return
        self._refresh_stats()
        if getattr(self, "_history_view", "summary") != "summary":
            self._refresh_log(status_log)

    def _refresh_stats(self):
        from .. import stats
        tiles = getattr(self, "_tiles", None)
        if (not tiles or not tiles[0][0].winfo_exists()
                or getattr(self, "_active_page", None) != "History" or not self.winfo_viewable()):
            return
        snap = stats.snapshot()
        d = snap["run"]
        ended = d.get("ended")
        self._stats_state.configure(
            text="●  Bot is running" if snap["running"] else
            (f"Bot is stopped  ·  last run ended {ended}" if ended else "Bot is stopped"),
            text_color=ACCENT if snap["running"] else MUTED)
        mpw = f"{d['min_per_wall']:.1f} min each" if d["min_per_wall"] is not None else ""
        spent = d["gold_spent"] + d["elixir_spent"]
        data = (
            (stats.fmt_time(d["seconds"]), "this run"),
            (f"{d['attacks']:,}", f"{d['per_hour']:.1f} / hour  ·  {d['per_hour'] / 2:.1f} / 30 min"),
            (f"{d['walls']:,}", f"{d['walls_per_hour']:.1f} / hour" + (f"  ·  {mpw}" if mpw else "")),
            (f"{spent:,}", f"🪙 {d['gold_spent']:,}  🧪 {d['elixir_spent']:,}"),
        )
        for i, (v, s) in enumerate(data):
            value, sub = self._tiles[i]
            value.configure(text=v)
            sub.configure(text=s)
        self._refresh_summary()
        self.after(1000, self._refresh_stats)

    def _set_history_view(self, view):
        self._history_view = view
        self._history_full = (view != "summary")
        self.show_page("History")

    def _toggle_history_view(self):
        next_view = "summary" if getattr(self, "_history_view", "summary") != "summary" else "session"
        self._set_history_view(next_view)

    def _history_summary(self, status_log):
        """The latest session at a glance (no scrolling): loot gathered, best attack, session info, recent lines."""
        from .. import history
        cards = ctk.CTkFrame(self.content, fg_color="transparent")
        cards.pack(fill="x", pady=(10, 0))
        self._sum = {}
        titles = ("💰  Loot gathered", "🔥  Best single attack", "🏡  My storage  (start → now)")
        for i, title in enumerate(titles):
            cards.grid_columnconfigure(i, weight=1, uniform="card")
            c = ctk.CTkFrame(cards, fg_color=CARD_BG, corner_radius=10, border_width=1, border_color=BORDER)
            c.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 4, 0 if i == 2 else 4))
            c.grid_columnconfigure(1, weight=1)
            ctk.CTkLabel(c, text=title, text_color=TEXT, anchor="w", font=ctk.CTkFont("Segoe UI", 12, "bold")).grid(
                row=0, column=0, columnspan=2, sticky="w", padx=12, pady=(8, 4))
            labels = (("🪙", "gold"), ("🧪", "elixir"), ("🟣", "dark"))
            for r, (name, key) in enumerate(labels, start=1):
                ctk.CTkLabel(c, text=name, text_color=MUTED, anchor="w", font=ctk.CTkFont("Segoe UI", 11)).grid(
                    row=r, column=0, sticky="w", padx=(12, 4))
                v = ctk.CTkLabel(c, text="-", text_color=TEXT, anchor="e", font=ctk.CTkFont("Segoe UI", 12, "bold"))
                v.grid(row=r, column=1, sticky="e", padx=(0, 12))
                self._sum[(i, key)] = v
            foot = ctk.CTkLabel(c, text="", text_color=MUTED, anchor="w", justify="left", wraplength=170,
                                font=ctk.CTkFont("Segoe UI", 10))
            foot.grid(row=4, column=0, columnspan=2, sticky="w", padx=12, pady=(4, 8))
            self._sum[(i, "foot")] = foot
        ctk.CTkLabel(self.content, text="Recent activity", text_color=TEXT, anchor="w",
                     font=ctk.CTkFont("Segoe UI", 12, "bold")).pack(fill="x", pady=(12, 4))
        box = ctk.CTkTextbox(self.content, fg_color="white", border_width=1, border_color=BORDER, text_color=TEXT,
                             font=ctk.CTkFont("Consolas", 11), wrap="none", height=150, activate_scrollbars=False)
        box.pack(fill="x")
        tb = box._textbox
        tb.configure(tabs=("96", "236", "366", "496", "626", "756"))
        tb.tag_configure("time", foreground="#9ca3af")
        for icon, color in self.TAG_COLORS.items():
            tb.tag_configure(f"ev{icon}", foreground=color, font=("Consolas", 11, "bold"))
        self._recent_box = box
        self._recent_last = None

    def _refresh_summary(self):
        from .. import history
        sums = getattr(self, "_sum", None)
        if not sums or not next(iter(sums.values())).winfo_exists():
            return
        d = history.last_session()
        icons = ("gold", "elixir", "dark")
        if d:
            att = d["attacks"]
            for k in icons:
                sums[(0, k)].configure(text=f"{d['loot'][k]:,}")
                peak = d["peak"][k]
                sums[(1, k)].configure(text=f"{peak[0]:,}")
            avg = {k: d["loot"][k] // att if att else 0 for k in icons}
            sums[(0, "foot")].configure(text=f"{att} attack{'s' if att != 1 else ''}  ·  average  🪙 {avg['gold']:,}  "
                                             f"🧪 {avg['elixir']:,}  🟣 {avg['dark']:,}")
            m0, m1 = d.get("mine0") or {}, d.get("mine1") or {}
            for k in icons:
                a, b = m0.get(k), m1.get(k)
                sums[(2, k)].configure(text="-" if a is None or b is None else
                                       f"{_short_num(a)} → {_short_num(b)}  ({'+' if b >= a else '-'}{_short_num(abs(b - a))})")
            sums[(2, "foot")].configure(text=f"{d['searches']:,} bases searched" +
                                        ("" if d["running"] else f"  ·  {d['reason']}"))
        events = history.recent_events(7)
        if events != self._recent_last:
            self._recent_last = events
            box = self._recent_box
            tb = box._textbox
            box.configure(state="normal")
            tb.delete("1.0", "end")
            for line in events or ["(nothing yet - start the bot and it will be written here)"]:
                parts = re.split(r"\s{2,}", line[11:].strip())[:4]      # the long note at the end does not fit
                if events:
                    ln = int(tb.index("end-1c").split(".")[0])
                    tb.insert("end", line[:11] + "\t" + "\t".join(parts) + "\n")
                    tb.tag_add("time", f"{ln}.0", f"{ln}.11")
                    for icon in self.TAG_COLORS:
                        if parts[0].startswith(icon):
                            tb.tag_add(f"ev{icon}", f"{ln}.12", f"{ln}.{12 + len(parts[0])}")
                            break
                else:
                    tb.insert("end", line)
            box.configure(state="disabled")

    def _refresh_log(self, status_log, lines=4000):
        box = getattr(self, "_log_box", None)
        if (box is None or not box.winfo_exists()
                or getattr(self, "_active_page", None) != "History" or not self.winfo_viewable()):
            return
        path = getattr(self, "_log_source", status_log.LOG_FILE)
        try:
            size = os.path.getsize(path)
        except OSError:
            size = 0
        if size != self._log_size:                       # only update when the file changed
            prev_offset = getattr(self, "_log_offset", 0)
            if self._log_filled and not getattr(self, "_log_empty_placeholder", False) and 0 < prev_offset <= size:
                try:
                    with open(path, "rb") as fh:
                        fh.seek(prev_offset)
                        raw_new = fh.read()
                    last_nl = raw_new.rfind(b"\n")
                    if last_nl >= 0:
                        chunk = raw_new[:last_nl + 1].decode("utf-8", errors="replace").splitlines(True)
                        self._log_offset = prev_offset + last_nl + 1
                        self._log_size = size
                        self._fill_history(box, chunk, append=True)
                except OSError:
                    self._log_offset = 0
            else:
                self._log_size = size
                self._log_offset = size
                text = status_log.tail_lines(path, max_lines=lines, max_bytes=1_048_576)
                if not text:
                    self._log_empty_placeholder = True
                    text = ["(nothing yet - start the bot and it will be written here)\n"]
                else:
                    self._log_empty_placeholder = False
                self._fill_history(box, text, append=False)
        self.after(1000, lambda: self._refresh_log(status_log))

    def _fill_history(self, box, lines, append=False):
        """Show the history with colours and real columns (tab stops, so emoji of any width still line up):
        times grey, each kind of event in its own colour, session / wall / report boxes as shaded panels."""
        tb = box._textbox
        at_end = box.yview()[1] > 0.98
        box.configure(state="normal")
        if not append:
            tb.delete("1.0", "end")
            self._log_kind = None
        kind = getattr(self, "_log_kind", None)           # which box we are inside (its title decides the colour)
        split = lambda text: "\t".join(re.split(r"\s{2,}", text.strip()))      # noqa: E731
        for raw in lines:
            line = raw.rstrip("\n")
            if line.startswith(("┌", "└")):
                kind = None
                tb.insert("end", "\n", ("gap",))
                continue
            if line.startswith(("├", "═")):
                continue
            if line.startswith("│"):
                content = line[1:].rstrip()
                if content.endswith("│"):
                    content = content[:-1]
                if kind is None:                           # the first row of a box is its title
                    kind = ("started" if "SESSION STARTED" in content else "report" if "SESSION REPORT" in content
                            else "wall" if "WALL UPGRADE" in content else "head")
                    tb.insert("end", " " + content.strip() + "\n", (kind,))
                else:
                    row = split(content) if content.strip() else ""
                    heading = bool(re.match(r"^\S+ [A-Z][A-Z ]{3,}", content.strip())) and "\t" not in row
                    tb.insert("end", ("\t" + row if row else "") + "\n", ("panel", "sect") if heading else ("panel",))
                continue
            if line.startswith("  📅"):
                tb.insert("end", line.strip() + "\n", ("day",))
                continue
            if line[:2].isdigit() and len(line) > 12 and line[8:12].strip() in ("AM", "PM"):   # an event line
                parts = re.split(r"\s{2,}", line[11:].strip())
                ln = int(tb.index("end-1c").split(".")[0])
                tb.insert("end", line[:11] + "\t" + "\t".join(parts) + "\n")
                tb.tag_add("time", f"{ln}.0", f"{ln}.11")
                for icon in self.TAG_COLORS:
                    if parts[0].startswith(icon):
                        tb.tag_add(f"ev{icon}", f"{ln}.12", f"{ln}.{12 + len(parts[0])}")
                        break
                continue
            tb.insert("end", line + "\n")
        self._log_kind = kind
        box.configure(state="disabled")
        if at_end or not self._log_filled:
            box.see("end")
        self._log_filled = True

    def _open_log_file(self, path):
        if os.path.exists(path):
            os.startfile(path)

    def _clear_log_file(self, path):
        if messagebox.askyesno("Clear", "Delete everything in this file?\nThis cannot be undone.", parent=self):
            try:
                open(path, "w", encoding="utf-8").close()
            except OSError:
                pass
            self._log_size = -1
            self._log_offset = 0
            self._log_filled = False

    # ---------- page: Attacks ----------
    def _page_attacks(self):
        top = ctk.CTkFrame(self.content, fg_color="transparent")
        top.pack(fill="x")
        left = ctk.CTkFrame(top, fg_color="transparent")
        left.pack(side="left", fill="x", expand=True)
        ctk.CTkLabel(left, text="Attacks", text_color=TEXT, font=ctk.CTkFont("Segoe UI", 18, "bold")).pack(anchor="w")
        ctk.CTkLabel(left, text="One folder = one attack. Put several recordings in a folder and the bot plays "
                                "one at random each time.", text_color=MUTED, wraplength=380, justify="left",
                     font=ctk.CTkFont("Segoe UI", 12)).pack(anchor="w", pady=(2, 0))
        self.tutorial_attack_target = ctk.CTkButton(
            top, text="+  New folder", width=120, height=36, fg_color=ACCENT, hover_color=ACCENT_HOVER,
            font=ctk.CTkFont("Segoe UI", 13, "bold"), command=self.new_attack_folder)
        self.tutorial_attack_target.pack(side="right")

        foot = ctk.CTkFrame(self.content, fg_color="transparent")
        foot.pack(side="bottom", fill="x", pady=(6, 0))
        small = {"width": 62, "height": 26, "font": ctk.CTkFont("Segoe UI", 11)}
        ctk.CTkButton(foot, text="Open", command=lambda: attacks.open_folder(), **small, **GHOST).pack(
            side="right", padx=2)
        ctk.CTkButton(foot, text="Change", command=self.change_attacks_dir, **small, **GHOST).pack(
            side="right", padx=2)
        ctk.CTkLabel(foot, text=attacks.attacks_dir() or "(not set)", text_color=MUTED, anchor="w",
                     font=ctk.CTkFont("Consolas", 10)).pack(side="left", fill="x", expand=True)

        lst = ctk.CTkScrollableFrame(self.content, fg_color="transparent",
                                     scrollbar_button_color="#d1d5db", scrollbar_button_hover_color="#b8bec6")
        lst.pack(fill="both", expand=True, pady=(10, 0))
        items = attacks.list_all()
        if not items:
            ctk.CTkLabel(lst, text="No attack folders yet.\nClick  + New folder,  then record your first attack.",
                         text_color=MUTED, justify="center").pack(pady=40)
            return
        folders = [a["folder"] for a in items]
        active = config.get("active_attack")
        opened = getattr(self, "_open_folder", None)
        if opened not in folders:
            opened = active if active in folders else None
        for a in items:
            self._attack_card(lst, a, a["folder"] == active, a["folder"] == opened)

    def _attack_card(self, parent, a, in_use, opened):
        f = a["folder"]
        is_smart = a.get("is_smart", False)
        card = self._card(parent)
        if in_use:
            card.configure(border_color=ACCENT, border_width=2)
        head = ctk.CTkFrame(card, fg_color="transparent", cursor="hand2")
        head.pack(fill="x", padx=12, pady=(10, 6 if opened else 10))
        head.grid_columnconfigure(0, weight=1)
        n = a["count"]
        title = ctk.CTkLabel(head, text=f"{'▾' if opened else '▸'}   {a['name']}", text_color=TEXT, anchor="w",
                             font=ctk.CTkFont("Segoe UI", 14, "bold"), cursor="hand2")
        title.grid(row=0, column=0, sticky="w")
        if is_smart:
            sub_text = "Built-in AI Auto-Deployer  ·  No recording required"
        else:
            sub_text = (f"{n} recording{'s' if n != 1 else ''}" if n else "empty") + (
                "  ·  one at random each attack" if n > 1 else "")
        sub = ctk.CTkLabel(head, text=sub_text,
                           text_color=MUTED, anchor="w", font=ctk.CTkFont("Segoe UI", 11), cursor="hand2")
        sub.grid(row=1, column=0, sticky="w", padx=(22, 0))
        for w in (head, title, sub):
            w.bind("<Button-1>", lambda e, f=f: self._toggle_folder(f))
        b = ctk.CTkFrame(head, fg_color="transparent")
        b.grid(row=0, column=1, rowspan=2, sticky="e")
        small = {"width": 62, "height": 26, "font": ctk.CTkFont("Segoe UI", 11)}
        if in_use:
            ctk.CTkLabel(b, text="✓ In use", text_color=ACCENT, width=62,
                         font=ctk.CTkFont("Segoe UI", 12, "bold")).pack(side="left", padx=2)
        else:
            ctk.CTkButton(b, text="Use", command=lambda f=f: self.select_attack(f), fg_color=ACCENT,
                          hover_color=ACCENT_HOVER, **small).pack(side="left", padx=2)
        if not is_smart:
            ctk.CTkButton(b, text="Rename", command=lambda f=f, nm=a["name"]: self.rename_attack(f, nm),
                          **small, **GHOST).pack(side="left", padx=2)
            self._danger_btn(b, "Delete", lambda f=f, nm=a["name"], n=n: self.delete_attack(f, nm, n), **small).pack(
                side="left", padx=2)
        if not opened:
            return
        body = ctk.CTkFrame(card, fg_color="transparent")
        body.pack(fill="x", padx=12, pady=(0, 10))
        if is_smart:
            if not getattr(self, "tutorial_attack_target", None):
                self.tutorial_attack_target = card
            info_txt = (
                "Automatically scans your live troop bar at battle start.\n"
                "• Deploys Siege Machine to breach the frontline\n"
                "• Deploys troops in balanced tactical formation\n"
                "• Deploys Heroes along the frontline\n"
                "• Casts Spells into enemy core\n"
                "Zero manual recordings needed - works with any army composition!"
            )
            ctk.CTkLabel(body, text=info_txt, text_color=MUTED, anchor="w", justify="left",
                         font=ctk.CTkFont("Segoe UI", 11)).pack(fill="x", pady=(4, 6))
            return
        recs = attacks.recordings(f)
        if not recs:
            ctk.CTkLabel(body, text="Nothing recorded yet.", text_color=MUTED, anchor="w",
                         font=ctk.CTkFont("Segoe UI", 11)).pack(fill="x", pady=(0, 6))
        for i, r in enumerate(recs, 1):
            row = ctk.CTkFrame(body, fg_color=CELL_BG, corner_radius=8)
            row.pack(fill="x", pady=2)
            row.grid_columnconfigure(1, weight=1)
            ctk.CTkLabel(row, text=f"Attack {i}", text_color=TEXT, font=ctk.CTkFont("Segoe UI", 12, "bold"),
                         width=70, anchor="w").grid(row=0, column=0, padx=(10, 4), pady=6)
            ctk.CTkLabel(row, text=f"{r['when']}   ·   {r['actions']} actions   ·   {r['duration']:.1f}s",
                         text_color=MUTED, anchor="w", font=ctk.CTkFont("Segoe UI", 11)).grid(
                row=0, column=1, sticky="w")
            self._danger_btn(row, "Delete", lambda f=f, rec=r["file"], i=i: self.delete_recording(f, rec, i),
                             **small).grid(row=0, column=2, padx=8)
        acts = ctk.CTkFrame(body, fg_color="transparent")
        acts.pack(fill="x", pady=(6, 0))
        record_btn = ctk.CTkButton(acts, text="●  Record new attack", width=150, height=30, fg_color=ACCENT,
                                   hover_color=ACCENT_HOVER, font=ctk.CTkFont("Segoe UI", 12, "bold"),
                                   command=lambda f=f: self.record_attack(f))
        record_btn.pack(side="left")
        self.tutorial_attack_target = record_btn
        ctk.CTkButton(acts, text="Open folder", command=lambda f=f: attacks.open_folder(f), **small,
                      **GHOST).pack(side="left", padx=8)

    def _toggle_folder(self, folder):
        self._open_folder = None if getattr(self, "_open_folder", None) == folder else folder
        self.show_page("Attacks")

    def new_attack_folder(self):
        name = self._ask_name("New folder", "Name of the attack (the folder):", raw=True)
        if not name:
            return
        try:
            folder = attacks.create(name)
        except (ValueError, OSError) as e:
            messagebox.showwarning("New folder", str(e), parent=self)
            return
        self._open_folder = folder
        if not config.get("active_attack"):
            config.update(active_attack=folder)
        self.show_page("Attacks")

    def record_attack(self, folder):
        # Do not reuse the saved Area Screen here.  It can belong to another
        # LDPlayer, or to this window before it was moved/resized.  Recording
        # global mouse positions against that stale rectangle permanently
        # shifts every normalized point in the saved attack.
        self._hide_for_capture()

        def done(events):
            self._restore_windows()
            if events is None:
                return
            if not any(e.get("pressed") is True for e in events):
                messagebox.showwarning("Record attack", "Nothing was recorded (no clicks).", parent=self)
                return
            attacks.save_recording(folder, events)
            self._open_folder = folder
            self.show_page("Attacks")

        def begin_recording():
            if config.INSTANCE:
                serial = config.get("device")
                region = launcher.live_region(serial)
                target = {"serial": serial, "region": region} if region else None
            else:
                target = launcher.screen_target(config.get("device"))
                region = target.get("region") if target else None
            if not target or not region:
                self._restore_windows()
                messagebox.showwarning(
                    "Record attack",
                    "A visible LDPlayer game screen could not be identified.\n\n"
                    "Open the LDPlayer you want to record (minimize other LDPlayers if needed), then try again.",
                    parent=self)
                return
            # Keep Screen + Mouse playback and later recording sessions on the
            # same freshly measured render surface.  The attack itself remains
            # portable because MouseRecorder stores normalized coordinates.
            region = list(region)
            config.update(game_region=region)
            RecordBar(self, region, done)

        # Once Settings is hidden, the LDPlayer underneath can become the
        # foreground window and screen_target() can identify it reliably.
        self.after(250, begin_recording)

    def change_attacks_dir(self):
        path = filedialog.askdirectory(parent=self, initialdir=attacks.attacks_dir() or "",
                                       title="Choose the attacks folder")
        if path:
            config.update(attacks_dir=os.path.normpath(path))
            self.show_page("Attacks")

    def select_attack(self, folder):
        config.update(active_attack=folder)
        self._open_folder = folder
        self.show_page("Attacks")

    def rename_attack(self, folder, name):
        new = self._ask_name("Rename folder", f"New name for '{name}':", initial=name, raw=True)
        if new and new != name:
            try:
                renamed = attacks.rename(folder, new)
            except (ValueError, OSError) as e:
                messagebox.showwarning("Rename folder", str(e), parent=self)
                return
            self._open_folder = renamed
            self.show_page("Attacks")

    def delete_attack(self, folder, name, count=0):
        if messagebox.askyesno("Delete folder", f"Delete the folder '{name}' and its {count} recording(s)?\n"
                                                "This cannot be undone.", parent=self):
            attacks.delete(folder)
            self.show_page("Attacks")

    def delete_recording(self, folder, rec, number):
        if messagebox.askyesno("Delete recording", f"Delete Attack {number}?\nThis cannot be undone.", parent=self):
            attacks.delete_recording(folder, rec)
            self.show_page("Attacks")

    # ---------- page: Click Points (CRUD) ----------
    def _page_points(self):
        top = ctk.CTkFrame(self.content, fg_color="transparent")
        top.pack(fill="x")
        left = ctk.CTkFrame(top, fg_color="transparent")
        left.pack(side="left", fill="x", expand=True)
        ctk.CTkLabel(left, text="Click Points", text_color=TEXT, font=ctk.CTkFont("Segoe UI", 18, "bold")).pack(anchor="w")
        ctk.CTkLabel(left, text="Exact spots the bot clicks. You pick them yourself (relative to the game area).",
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
        self._thumbs_point = []
        q = self.point_search.get().strip().lower()
        # newest first (saved in the order they were made)
        items = [(n, i) for n, i in reversed(list((config.get("points") or {}).items())) if q in n.lower()]
        if not items:
            ctk.CTkLabel(self.point_list, text="No points yet. Click '+ New Point' to add one." if not q
                         else "No matches.", text_color=MUTED).pack(pady=30)
            return
        self._rows_in_chunks(items, lambda it: self._point_row(*it), "points")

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
                self._thumbs_point.append(thumb)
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
            messagebox.showwarning("Click Point", "Detect the Area Screen first (Game Screen page).", parent=self)
            return
        self._hide_for_capture()
        self.after(250, lambda: PointOverlay(self, region, lambda x, y, t: self._point_done(x, y, t, name),
                                             on_close=self._restore_windows))

    def _point_done(self, x, y, thumb, name=None):
        if name is None:
            name = self._ask_name("New Point", "Click point name (e.g. attack_button):")
            if not name:
                return
            if name in (config.get("points") or {}) and not messagebox.askyesno(
                    "Click Point", f"'{name}' already exists. Replace it?", parent=self):
                return
        points.save(name, x, y, config.get("game_region"), thumb)
        self.show_page("Click Points")

    # Read (verify on screen)
    def preview_point(self, name):
        region = config.get("game_region")
        info = (config.get("points") or {}).get(name)
        if not region or not info:
            messagebox.showwarning("Preview", "An Area Screen is needed to preview.", parent=self)
            return
        x, y = points.to_screen(info["rel"], region)
        FlashBox(self, (x - 10, y - 10, 20, 20), name)

    # Update (name)
    def rename_point(self, name):
        new = self._ask_name("Rename", f"New name for '{name}':", initial=name)
        if not new or new == name:
            return
        if not points.rename(name, new):
            messagebox.showwarning("Rename", f"'{new}' already exists.", parent=self)
            return
        self._fill_point_list()

    # Delete
    def delete_point(self, name):
        if messagebox.askyesno("Delete point", f"Delete '{name}'?", parent=self):
            points.delete(name)
            self._fill_point_list()

    def _ask_name(self, title, prompt, initial="", raw=False):
        """raw=True keeps spaces/symbols (display names); otherwise a file-safe name."""
        dlg = ctk.CTkInputDialog(title=title, text=prompt, button_fg_color=ACCENT, button_hover_color=ACCENT_HOVER)
        dlg.attributes("-topmost", True)
        if initial:
            dlg.after(60, lambda: dlg._entry.insert(0, initial))
        text = dlg.get_input() or ""
        return text.strip() if raw else snips.safe_name(text)
