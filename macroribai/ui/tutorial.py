"""Interactive step-by-step walkthrough tutorial for new users (English).

Every step points to a real UI element with a glowing spotlight and pointer arrow.
Automatically opens and highlights the Floating Controller, Start Dialog, and Settings.
Features lightweight, concise text for effortless reading.
"""
import tkinter as tk
import customtkinter as ctk

from .. import config

KEY = "#010203"
ACCENT = "#12b8b8"
ACCENT_HOVER = "#0fa1a1"
ACCENT_LIGHT = "#f0fdfa"
ACCENT_BORDER = "#99f6e4"
TEXT = "#111827"
MUTED = "#64748b"
BORDER = "#e2e8f0"

STEPS = [
    {
        "badge": "STEP 1 OF 6",
        "icon": "🎯",
        "title": "Floating Controller",
        "action": "bubble",
        "text": (
            "• Draggable: Move anywhere along your screen edge.\n\n"
            "• Click to Open: Expands the quick-action control menu."
        ),
        "tip": "💡 Stays on top so you can pause or stop the bot anytime.",
        "btn_text": "Next ➔",
    },
    {
        "badge": "STEP 2 OF 6",
        "icon": "▶️",
        "title": "Start / Play Button",
        "action": "play_btn",
        "text": (
            "• Click Play (▶): Opens your attack & loot settings.\n\n"
            "• Quick Start: Farm instantly with your saved presets."
        ),
        "tip": "💡 Turns into a red Stop (■) button while the bot is active.",
        "btn_text": "Next ➔",
    },
    {
        "badge": "STEP 3 OF 6",
        "icon": "💰",
        "title": "Loot Targets & Auto-End",
        "action": "start_loot",
        "text": (
            "• Minimum Loot: Bot only attacks bases matching these amounts.\n\n"
            "• Auto-End: Surrenders once target loot or 50% is reached.\n\n"
            "• Wall Upgrades: Auto-upgrades walls with extra gold & elixir."
        ),
        "tip": "💡 Save Presets in the top-right to easily switch accounts.",
        "btn_text": "Next ➔",
    },
    {
        "badge": "STEP 4 OF 6",
        "icon": "⚡",
        "title": "Background (ADB) Mode",
        "action": "start_adb",
        "text": (
            "• Multitask Freely: Bot runs in the background.\n\n"
            "• Free Mouse & Keyboard: Use your PC with zero interference.\n\n"
            "• Hidden Emulator: LDPlayer can be covered or minimized."
        ),
        "tip": "💡 Always choose ADB Mode for smooth background farming.",
        "btn_text": "Next ➔",
    },
    {
        "badge": "STEP 5 OF 6",
        "icon": "⚙️",
        "title": "Settings & Attacks",
        "action": "settings_attacks",
        "text": (
            "• Custom Attacks: Record your own troop deployment.\n\n"
            "• New & Record: Drop troops in-game to save your strategy.\n\n"
            "• Connection Test: Test emulator connection in the ADB tab."
        ),
        "tip": "💡 Multiple recordings in one folder are randomly varied.",
        "btn_text": "Next ➔",
    },
    {
        "badge": "STEP 6 OF 6",
        "icon": "🛡️",
        "title": "Hotkeys & Ready to Farm!",
        "action": "hotkeys",
        "text": (
            "• Shift + Esc: Emergency stop (halts instantly anytime).\n\n"
            "• Ctrl + Shift + R: Saves the last 5 minutes of video.\n\n"
            "• You're Ready: Open LDPlayer and click Play (▶)!"
        ),
        "tip": "🎉 You can replay this tour anytime by pressing Ctrl+Shift+T or F1.",
        "btn_text": "Get Started! 🎉",
    },
]


class SpotlightOverlay(tk.Toplevel):
    """Fullscreen transparent overlay drawing spotlight rings and pointer guides around UI elements."""

    def __init__(self, master):
        super().__init__(master)
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.config(bg=KEY)
        self.attributes("-transparentcolor", KEY)
        try:
            import ctypes
            user32 = ctypes.windll.user32
            self.origin_x = user32.GetSystemMetrics(76)  # SM_XVIRTUALSCREEN
            self.origin_y = user32.GetSystemMetrics(77)  # SM_YVIRTUALSCREEN
            sw = user32.GetSystemMetrics(78)             # SM_CXVIRTUALSCREEN
            sh = user32.GetSystemMetrics(79)             # SM_CYVIRTUALSCREEN
        except Exception:
            self.origin_x = self.origin_y = 0
            sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        self.virtual_width, self.virtual_height = sw, sh
        self.geometry(f"{sw}x{sh}{self.origin_x:+d}{self.origin_y:+d}")
        self.canvas = tk.Canvas(self, bg=KEY, highlightthickness=0, width=sw, height=sh)
        self.canvas.pack(fill="both", expand=True)

    def draw_spotlight(self, target_box, card_rect=None):
        """Draw a clean guide around a live screen-space widget rectangle."""
        c = self.canvas
        c.delete("all")
        if not target_box:
            return
        x, y, w, h = target_box
        x -= self.origin_x
        y -= self.origin_y
        pad = 8
        x1, y1, x2, y2 = x - pad, y - pad, x + w + pad, y + h + pad
        c.create_rectangle(x1 - 4, y1 - 4, x2 + 4, y2 + 4, outline="#99f6e4", width=3)
        c.create_rectangle(x1, y1, x2, y2, outline=ACCENT, width=3)

        if card_rect:
            kx, ky, kw, kh = card_rect
            kx, ky = kx - self.origin_x, ky - self.origin_y
            cx, cy = x + w / 2, y + h / 2
            if kx > cx:
                start_x, start_y = kx, ky + kh / 2
                arrow_tip_x = x2 + 10
            else:
                start_x, start_y = kx + kw, ky + kh / 2
                arrow_tip_x = x1 - 10
            arrow_tip_y = cy
            c.create_line(start_x, start_y, arrow_tip_x, arrow_tip_y, fill=ACCENT, width=3,
                          arrow=tk.LAST, arrowshape=(11, 13, 5))


class TutorialCard(ctk.CTkToplevel):
    """The floating dialog card containing step content, navigation, and tips."""

    def __init__(self, master, manager):
        super().__init__(master)
        self.manager = manager
        self.title("Macrorivai Quick Tour")
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.configure(fg_color="#f8fafc")

        # Outer border card
        self.card = ctk.CTkFrame(self, fg_color="white", corner_radius=16,
                                 border_width=2, border_color=ACCENT)
        self.card.pack(fill="both", expand=True, padx=4, pady=4)

        # Top Bar: Badge + Dots + Close Button
        top_bar = ctk.CTkFrame(self.card, fg_color="transparent")
        top_bar.pack(fill="x", padx=16, pady=(14, 6))

        self.badge = ctk.CTkLabel(top_bar, text="STEP 1 OF 6",
                                  fg_color=ACCENT_LIGHT, text_color=ACCENT,
                                  corner_radius=6, height=24, padx=10,
                                  font=ctk.CTkFont("Segoe UI", 11, "bold"))
        self.badge.pack(side="left")

        self.dots_label = ctk.CTkLabel(top_bar, text="● ○ ○ ○ ○ ○", text_color=MUTED,
                                       font=ctk.CTkFont("Segoe UI", 13, "bold"))
        self.dots_label.pack(side="left", padx=12)

        close_btn = ctk.CTkButton(top_bar, text="✕ Skip", width=70, height=24,
                                  fg_color="transparent", hover_color="#fee2e2",
                                  text_color="#ef4444", font=ctk.CTkFont("Segoe UI", 11, "bold"),
                                  command=self.manager.close)
        close_btn.pack(side="right")

        # Header: Icon + Title
        header = ctk.CTkFrame(self.card, fg_color="transparent")
        header.pack(fill="x", padx=16, pady=(4, 8))

        self.icon_label = ctk.CTkLabel(header, text="🎯", font=ctk.CTkFont("Segoe UI", 24))
        self.icon_label.pack(side="left", padx=(0, 8))

        self.title_label = ctk.CTkLabel(header, text="", text_color=TEXT, anchor="w",
                                        font=ctk.CTkFont("Segoe UI", 16, "bold"))
        self.title_label.pack(side="left", fill="x", expand=True)

        # Divider line
        ctk.CTkFrame(self.card, height=1, fg_color=BORDER).pack(fill="x", padx=16, pady=(0, 10))

        # Body text area
        self.body_label = ctk.CTkLabel(self.card, text="", text_color=TEXT, anchor="nw", justify="left",
                                       wraplength=430, font=ctk.CTkFont("Segoe UI", 12))
        self.body_label.pack(fill="x", padx=18, pady=(0, 10))

        # Tip box container
        self.tip_frame = ctk.CTkFrame(self.card, fg_color=ACCENT_LIGHT, corner_radius=10,
                                      border_width=1, border_color=ACCENT_BORDER)
        self.tip_frame.pack(fill="x", padx=16, pady=(0, 12))

        self.tip_label = ctk.CTkLabel(self.tip_frame, text="", text_color="#0f766e", anchor="w",
                                      justify="left", wraplength=420, font=ctk.CTkFont("Segoe UI", 11))
        self.tip_label.pack(fill="x", padx=12, pady=10)

        # Bottom Bar: Checkbox + Nav buttons
        bottom_bar = ctk.CTkFrame(self.card, fg_color="transparent")
        bottom_bar.pack(fill="x", padx=16, pady=(0, 14))

        self.dont_show_var = tk.BooleanVar(value=True)
        self.chk_dont_show = ctk.CTkCheckBox(bottom_bar, text="Don't show again",
                                             variable=self.dont_show_var,
                                             fg_color=ACCENT, hover_color=ACCENT_HOVER,
                                             text_color=MUTED, font=ctk.CTkFont("Segoe UI", 11),
                                             checkbox_width=16, checkbox_height=16)
        self.chk_dont_show.pack(side="left")

        self.btn_next = ctk.CTkButton(bottom_bar, text="Next ➔", width=116, height=34,
                                      corner_radius=8, fg_color=ACCENT, hover_color=ACCENT_HOVER,
                                      text_color="white", font=ctk.CTkFont("Segoe UI", 12, "bold"),
                                      command=self.manager.next_step)
        self.btn_next.pack(side="right", padx=(6, 0))

        self.btn_back = ctk.CTkButton(bottom_bar, text="⬅ Back", width=95, height=34,
                                      corner_radius=8, fg_color="#f1f5f9", hover_color="#e2e8f0",
                                      text_color=TEXT, font=ctk.CTkFont("Segoe UI", 12),
                                      command=self.manager.prev_step)
        self.btn_back.pack(side="right")

        for w in (self.card, header, self.title_label):
            w.bind("<ButtonPress-1>", self._drag_start)
            w.bind("<B1-Motion>", self._drag_move)

        self.bind("<Right>", lambda e: self.manager.next_step())
        self.bind("<Return>", lambda e: self.manager.next_step())
        self.bind("<Left>", lambda e: self.manager.prev_step())
        self.bind("<Escape>", lambda e: self.manager.close())

    def _drag_start(self, e):
        self._drag = (e.x_root - self.winfo_x(), e.y_root - self.winfo_y())

    def _drag_move(self, e):
        dx, dy = self._drag
        self.geometry(f"+{e.x_root - dx}+{e.y_root - dy}")


class TutorialGuide:
    """Coordinates the tutorial walkthrough steps, spotlight overlay, card position, and child windows."""

    def __init__(self, app, on_run_bot=None):
        self.app = app
        self.on_run_bot = on_run_bot or (lambda *args: None)
        self.step_idx = 0
        self.overlay = SpotlightOverlay(app)
        self.card = TutorialCard(app, self)
        self.start_dialog = None
        self.settings_win = None
        self._draw_job = None
        self.show_step(0)

    def show_step(self, idx):
        self.step_idx = max(0, min(idx, len(STEPS) - 1))
        step = STEPS[self.step_idx]

        # Update card contents
        self.card.badge.configure(text=step["badge"])
        dots = ["●" if i == self.step_idx else "○" for i in range(len(STEPS))]
        self.card.dots_label.configure(text=" ".join(dots))
        self.card.icon_label.configure(text=step["icon"])
        self.card.title_label.configure(text=step["title"])
        self.card.body_label.configure(text=step["text"])
        self.card.tip_label.configure(text=step["tip"])
        self.card.btn_next.configure(text=step["btn_text"])
        self.card.btn_back.configure(state="normal" if self.step_idx > 0 else "disabled")

        action = step.get("action")

        # Handle window states and element pointing per step
        if action == "bubble":
            self._close_start_dialog()
            self._close_settings()
            if hasattr(self.app, "expanded") and self.app.expanded:
                self.app.expanded = False
                self.app._render()

        elif action == "play_btn":
            self._close_start_dialog()
            self._close_settings()
            if hasattr(self.app, "show_controls"):
                self.app.show_controls()

        elif action in ("start_loot", "start_adb"):
            self._close_settings()
            self._ensure_start_dialog()

        elif action == "settings_attacks":
            self._close_start_dialog()
            self._ensure_settings()
            self.settings_win.update_idletasks()
            self.settings_win.show_page("Attacks", cached=True)
            self.settings_win.update_idletasks()

        elif action == "hotkeys":
            self._close_start_dialog()
            self._close_settings()
            if hasattr(self.app, "show_controls"):
                self.app.show_controls()
        # Child windows center themselves asynchronously. Measure the real widgets only after
        # that layout pass, rather than guessing offsets from the parent window.
        if self._draw_job is not None:
            try:
                self.card.after_cancel(self._draw_job)
            except Exception:
                pass
        self._draw_job = self.card.after(140, lambda i=self.step_idx: self._draw_step(i))

    @staticmethod
    def _widget_screen_box(widget):
        try:
            widget.update_idletasks()
            if not widget.winfo_exists() or not widget.winfo_viewable():
                return None
            return (widget.winfo_rootx(), widget.winfo_rooty(),
                    max(1, widget.winfo_width()), max(1, widget.winfo_height()))
        except Exception:
            return None

    def _draw_step(self, idx):
        if idx != self.step_idx or not self.card.winfo_exists():
            return
        action = STEPS[idx].get("action")
        target = None
        if action == "bubble":
            target = self._get_bubble_screen_box()
        elif action == "play_btn":
            target = self._get_btn_screen_box(0)
        elif action == "start_loot" and self.start_dialog is not None:
            target = self._widget_screen_box(getattr(self.start_dialog, "target_loot_anchor", None))
        elif action == "start_adb" and self.start_dialog is not None:
            target = self._widget_screen_box(getattr(self.start_dialog, "adb_switch", None))
        elif action == "settings_attacks" and self.settings_win is not None:
            target = self._widget_screen_box(getattr(self.settings_win, "tutorial_attack_target", None))
        elif action == "hotkeys":
            target = self._get_btn_screen_box(1)

        self._position_card(target)
        self.card.update_idletasks()
        card_rect = (self.card.winfo_rootx(), self.card.winfo_rooty(),
                     self.card.winfo_width(), self.card.winfo_height()) if target else None
        self.overlay.draw_spotlight(target, card_rect=card_rect)
        self.overlay.lift()
        self.card.lift()

    def _ensure_start_dialog(self):
        if self.start_dialog is None or not self.start_dialog.winfo_exists():
            from .start_dialog import StartDialog
            self.start_dialog = StartDialog(self.app, self.on_run_bot)
            self.start_dialog.update_idletasks()

    def _close_start_dialog(self):
        if self.start_dialog is not None:
            try:
                if self.start_dialog.winfo_exists():
                    self.start_dialog.destroy()
            except Exception:
                pass
            self.start_dialog = None

    def _ensure_settings(self):
        if self.settings_win is None or not self.settings_win.winfo_exists():
            from .settings import SettingsWindow
            self.settings_win = SettingsWindow(self.app)
            self.settings_win.update_idletasks()

    def _close_settings(self):
        if self.settings_win is not None:
            try:
                if self.settings_win.winfo_exists():
                    self.settings_win.destroy()
            except Exception:
                pass
            self.settings_win = None

    def _get_bubble_screen_box(self):
        try:
            bx, by = self.app._bubble_center()
            return (int(self.app.winfo_rootx() + bx - 24), int(self.app.winfo_rooty() + by - 24), 48, 48)
        except Exception:
            return None

    def _get_btn_screen_box(self, index=0):
        try:
            centers = self.app._btn_centers()
            if index < len(centers):
                bx, by = centers[index]
                return (int(self.app.winfo_rootx() + bx - 18), int(self.app.winfo_rooty() + by - 18), 36, 36)
        except Exception:
            pass
        return None

    def _position_card(self, target):
        cw = 480
        self.card.update_idletasks()
        ch = max(270, min(410, self.card.winfo_reqheight()))
        left, top = self.overlay.origin_x, self.overlay.origin_y
        right = left + self.overlay.virtual_width
        bottom = top + self.overlay.virtual_height

        if target:
            tx, ty, tw, th = target
            target_cx, target_cy = tx + tw / 2, ty + th / 2
            if target_cx > (left + right) / 2:
                cx = max(left + 20, tx - cw - 55)
            else:
                cx = min(right - cw - 20, tx + tw + 55)
            cy = max(top + 30, min(target_cy - ch / 2, bottom - ch - 50))
        else:
            cx = left + (right - left - cw) // 2
            cy = top + max(30, (bottom - top - ch) // 2)

        self.card.geometry(f"{cw}x{ch}+{int(cx)}+{int(cy)}")

    def next_step(self):
        if self.step_idx + 1 < len(STEPS):
            self.show_step(self.step_idx + 1)
        else:
            self.close()

    def prev_step(self):
        if self.step_idx > 0:
            self.show_step(self.step_idx - 1)

    def close(self):
        if self.card.dont_show_var.get():
            config.update(tutorial_completed=True)
        self._close_start_dialog()
        self._close_settings()
        try:
            if hasattr(self.app, "expanded") and self.app.expanded:
                self.app.expanded = False
                self.app._render()
        except Exception:
            pass
        try:
            self.card.destroy()
        except Exception:
            pass
        try:
            self.overlay.destroy()
        except Exception:
            pass


_active_tutorial = None


def start_tutorial(app, force=False, on_run_bot=None):
    """Start or restart the tutorial walkthrough."""
    global _active_tutorial
    if _active_tutorial is not None:
        try:
            _active_tutorial.close()
        except Exception:
            pass
        _active_tutorial = None

    if force or not config.get("tutorial_completed"):
        _active_tutorial = TutorialGuide(app, on_run_bot=on_run_bot)
        return _active_tutorial
    return None
