"""Access code activation dialog matching Macrorivai's clean light/teal style."""
from __future__ import annotations

import queue
import threading
import customtkinter as ctk
from PIL import Image

from .. import app_update, licensing

BG = "#f6f7f9"
CARD = "#ffffff"
BORDER = "#e4e7ec"
TEXT = "#111827"
MUTED = "#6b7280"
ACCENT = "#0d9488"
ACCENT_HOVER = "#0f766e"
DANGER = "#b91c1c"


class LicenseDialog(ctk.CTkToplevel):
    """Modal prompt asking the user to redeem or switch a one-time access code."""

    def __init__(self, parent=None, status_message="", allow_cancel=False):
        super().__init__(parent)
        self.title("Macrorivai - Access Code")
        from .settings import LOGO, apply_window_icon
        apply_window_icon(self)
        self.configure(fg_color=BG)
        self.resizable(False, False)
        self.activated_state = None
        self._busy = False
        self._closed = False
        self._action_seq = 0
        self._poll_job = None
        self._timeout_job = None
        self._ui_queue: queue.Queue = queue.Queue()
        self._allow_cancel = allow_cancel

        self.protocol("WM_DELETE_WINDOW", self._on_close)

        card = ctk.CTkFrame(self, fg_color=CARD, border_color=BORDER, border_width=1, corner_radius=12)
        card.pack(fill="both", expand=True, padx=18, pady=18)

        head = ctk.CTkFrame(card, fg_color="transparent")
        head.pack(anchor="w", padx=20, pady=(18, 4))
        self._logo = None
        try:
            self._logo = ctk.CTkImage(Image.open(LOGO), size=(28, 28))
            ctk.CTkLabel(head, image=self._logo, text="").pack(side="left", padx=(0, 8))
        except Exception:
            pass
        ctk.CTkLabel(
            head, text="Activate Macrorivai", text_color=TEXT,
            font=ctk.CTkFont("Segoe UI", 19, "bold"),
        ).pack(side="left")

        show_trial = (
            licensing.current_state() is None
            and not licensing.saved_code().startswith("MR-TRY-")
        )
        sub_text = (
            "Start a one-time 3-Day Free Trial or enter your access code. Once activated, it locks to this PC."
            if show_trial
            else "Enter your access code to activate or switch plans. Once activated, it locks to this PC."
        )
        self.sub_lbl = ctk.CTkLabel(
            card,
            text=sub_text,
            text_color=MUTED, wraplength=444, justify="left",
            font=ctk.CTkFont("Segoe UI", 12),
        )
        self.sub_lbl.pack(anchor="w", padx=20, pady=(0, 12))

        self.entry = ctk.CTkEntry(
            card, width=444, height=38, placeholder_text="MR-XXXX-XXXX-XXXX",
            font=ctk.CTkFont("Consolas", 14, "bold"),
        )
        saved = licensing.saved_code()
        if saved and not allow_cancel:
            self.entry.insert(0, saved)
        self.entry.pack(padx=20, pady=(0, 8))
        self.entry.bind("<Return>", lambda _e: self._submit())

        self.status_lbl = ctk.CTkLabel(
            card, text=status_message, text_color=DANGER if status_message else MUTED,
            wraplength=444, justify="left", font=ctk.CTkFont("Segoe UI", 12),
        )
        self.status_lbl.pack(anchor="w", padx=20, pady=(0, 12))

        hwid_short = licensing.machine_hwid()[:20] + "…"
        ctk.CTkLabel(
            card, text=f"PC ID: {hwid_short}", text_color=MUTED,
            font=ctk.CTkFont("Consolas", 11),
        ).pack(anchor="w", padx=20, pady=(0, 12))

        btns = ctk.CTkFrame(card, fg_color="transparent")
        btns.pack(fill="x", padx=20, pady=(0, 18))
        self._btns = btns

        self.trial_btn = None
        if show_trial:
            self._create_trial_button()

        self.activate_btn = ctk.CTkButton(
            btns, text="Activate", height=36, width=104, fg_color=ACCENT, hover_color=ACCENT_HOVER,
            font=ctk.CTkFont("Segoe UI", 13, "bold"), command=self._submit,
        )
        self.activate_btn.pack(side="right", padx=(8, 0))

        self.cancel_btn = ctk.CTkButton(
            btns, text="Cancel" if allow_cancel else "Exit", height=36, width=76,
            fg_color="#e5e7eb", hover_color="#d1d5db", text_color=TEXT,
            command=self._on_close,
        )
        self.cancel_btn.pack(side="right", padx=(8, 0))

        self.refresh_btn = ctk.CTkButton(
            btns, text="Refresh", height=36, width=84,
            fg_color="transparent", border_width=1, border_color=BORDER,
            text_color=TEXT, hover_color="#eef2f5",
            font=ctk.CTkFont("Segoe UI", 12, "bold"), command=self._refresh,
        )
        self.refresh_btn.pack(side="right")

        self.update_idletasks()
        w, h = 520, self.winfo_reqheight() + 8
        sx, sy = self.winfo_screenwidth(), self.winfo_screenheight()
        self.geometry(f"{w}x{h}+{(sx - w) // 2}+{(sy - h) // 2}")
        self.attributes("-topmost", True)
        self.entry.focus_set()
        self._schedule_poll()

        if show_trial:
            threading.Thread(target=self._check_trial_availability, daemon=True).start()

    def _create_trial_button(self):
        if self.trial_btn is not None and self.trial_btn.winfo_exists():
            return
        self.trial_btn = ctk.CTkButton(
            self._btns, text="3-Day Free Trial", height=36, width=126,
            fg_color="transparent", border_width=1, border_color=ACCENT,
            text_color=ACCENT, hover_color="#e6fffa",
            font=ctk.CTkFont("Segoe UI", 12, "bold"), command=self._start_trial,
        )
        self.trial_btn.pack(side="left")

    def _show_trial_option(self):
        if self._closed or not self.winfo_exists():
            return
        self._create_trial_button()
        self.sub_lbl.configure(
            text="Start a one-time 3-Day Free Trial or enter your access code. Once activated, it locks to this PC."
        )

    def _schedule_poll(self):
        if self._closed:
            return
        try:
            if self.winfo_exists():
                self._poll_job = self.after(40, self._poll_results)
        except Exception:
            self._poll_job = None

    def _poll_results(self):
        self._poll_job = None
        if self._closed:
            return
        try:
            if not self.winfo_exists():
                return
        except Exception:
            return
        while True:
            try:
                item = self._ui_queue.get_nowait()
            except queue.Empty:
                break
            kind = item[0]
            if kind == "trial_avail":
                if not item[1]:
                    self._hide_trial_option()
            elif kind == "action_done":
                _, seq, ok, msg, state = item
                if seq == self._action_seq:
                    self._done(ok, msg, state)
        if not self._closed:
            self._schedule_poll()

    def _hide_trial_option(self):
        if self._closed or not self.winfo_exists():
            return
        if self.trial_btn is not None and self.trial_btn.winfo_exists():
            self.trial_btn.pack_forget()
            self.trial_btn = None
        self.sub_lbl.configure(
            text="Enter your access code to activate or switch plans. Once activated, it locks to this PC."
        )

    def _check_trial_availability(self):
        try:
            avail = licensing.is_trial_available()
        except Exception:
            avail = True
        self._ui_queue.put(("trial_avail", avail))

    def _cancel_jobs(self):
        for attr in ("_poll_job", "_timeout_job"):
            job = getattr(self, attr, None)
            if job is not None:
                try:
                    self.after_cancel(job)
                except Exception:
                    pass
                setattr(self, attr, None)

    def destroy(self):
        self._closed = True
        self._busy = False
        self._action_seq += 1
        self._cancel_jobs()
        super().destroy()

    def _on_close(self):
        self.activated_state = None
        try:
            if self.winfo_exists():
                self.destroy()
                return
        except Exception:
            pass
        self._closed = True
        self._busy = False
        self._action_seq += 1
        self._cancel_jobs()

    def _on_timeout(self, seq):
        self._timeout_job = None
        if self._closed or not self._busy or seq != self._action_seq:
            return
        self._action_seq += 1
        self._done(False, "License server request timed out. Please try again.", None)

    def _run_action(self, fn, *, status_text, busy_btn=None, busy_text="Verifying…"):
        if self._busy or self._closed:
            return
        self._busy = True
        self._action_seq += 1
        seq = self._action_seq
        self.activate_btn.configure(state="disabled")
        self.refresh_btn.configure(state="disabled")
        if busy_btn is None:
            busy_btn = self.activate_btn
        if busy_btn is not None and busy_btn.winfo_exists():
            busy_btn.configure(text=busy_text)
        if self.trial_btn is not None and self.trial_btn.winfo_exists():
            self.trial_btn.configure(state="disabled")
        self.status_lbl.configure(text=status_text, text_color=MUTED)
        if self._timeout_job is not None:
            try:
                self.after_cancel(self._timeout_job)
            except Exception:
                pass
        try:
            self._timeout_job = self.after(20000, lambda s=seq: self._on_timeout(s))
        except Exception:
            self._timeout_job = None

        def work():
            try:
                ok, msg, state = fn()
            except Exception as exc:
                ok, msg, state = False, f"Activation error: {exc}", None
            self._ui_queue.put(("action_done", seq, ok, msg, state))

        threading.Thread(target=work, daemon=True).start()

    def _submit(self):
        code = self.entry.get().strip().upper()
        if not code:
            msg = (
                "Please enter an access code or click 3-Day Free Trial."
                if self.trial_btn is not None
                else "Please enter an access code."
            )
            self.status_lbl.configure(text=msg, text_color=DANGER)
            return
        self._run_action(
            lambda: licensing.activate(code),
            status_text="Contacting license server…",
            busy_btn=self.activate_btn,
            busy_text="Verifying…",
        )

    def _start_trial(self):
        self._run_action(
            licensing.activate_trial,
            status_text="Activating 3-Day Free Trial…",
            busy_btn=self.activate_btn,
            busy_text="Verifying…",
        )

    def _refresh(self):
        code = self.entry.get().strip().upper()
        self._run_action(
            lambda c=code: licensing.refresh_status(c),
            status_text="Refreshing license status…",
            busy_btn=self.refresh_btn,
            busy_text="Refreshing…",
        )

    def _done(self, ok, msg, state):
        if self._closed or not self.winfo_exists():
            return
        self._busy = False
        self.activate_btn.configure(state="normal", text="Activate")
        self.refresh_btn.configure(state="normal", text="Refresh")
        if self.trial_btn is not None and self.trial_btn.winfo_exists():
            self.trial_btn.configure(state="normal")
        if ok and state is not None:
            self.activated_state = state
            self._closed = True
            self.destroy()
            return
        low = str(msg).lower()
        if "already been used" in low:
            self._hide_trial_option()
        elif "trial is available on this pc" in low:
            self._show_trial_option()
            self.status_lbl.configure(
                text="3-Day Free Trial is available! Click 3-Day Free Trial to start.",
                text_color=ACCENT,
            )
            return
        self.status_lbl.configure(text=msg, text_color=DANGER)


def prompt_activation(status_message="") -> bool:
    """Open a standalone activation prompt before main ChatHead starts. True when activated."""
    root = ctk.CTk()
    root.withdraw()
    dlg = LicenseDialog(root, status_message=status_message, allow_cancel=False)
    app_update.schedule_startup_check(dlg, delay_ms=800)
    root.wait_window(dlg)
    ok = dlg.activated_state is not None
    try:
        root.destroy()
    except Exception:
        pass
    return ok
