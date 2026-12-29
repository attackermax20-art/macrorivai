"""Review detected issues after the macro stops."""
import base64
import io
import queue
import threading
from datetime import datetime

import customtkinter as ctk
from PIL import Image

from .. import bug_reports


REPORT_TITLES = {
    "smart_no_cards": "Deployment bar unreadable",
    "smart_remaining": "Units left after Smart Deploy",
    "smart_error": "Smart Deploy error",
    "macro_stopped": "Macro stopped unexpectedly",
    "ldplayer_popup": "LDPlayer popup blocking the game",
    "unknown_screen": "Unrecognized screen",
    "step_failed": "Macro step entered recovery",
    "wall_price_unreadable": "Wall price unreadable",
    "unexpected_battle_transition": "Unexpected jump into battle",
}


class BugReportDialog(ctk.CTkToplevel):
    def __init__(self, parent, reports):
        super().__init__(parent)
        self.withdraw()
        self._reports = list(reports)
        self._selected = 0
        self._busy = False
        self.title("Macrorivai · Bug detected")
        self.configure(fg_color="#ffffff")
        self.resizable(False, False)
        self.attributes("-topmost", True)
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.bind("<Escape>", self._close)

        scale = ctk.ScalingTracker.get_window_scaling(self)
        width = min(660, max(300, int((self.winfo_screenwidth() - 36) / scale)))
        height = min(640, max(320, int((self.winfo_screenheight() - 92) / scale)))
        left = max(0, (self.winfo_screenwidth() - int(width * scale)) // 2)
        top = max(0, (self.winfo_screenheight() - int(height * scale)) // 2)
        self.geometry(f"{width}x{height}+{left}+{top}")

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", padx=20, pady=(13, 6))
        self._send_all = ctk.CTkButton(header, text="Send All", command=self._upload_all, width=86, height=34,
                                      fg_color="#087f82", hover_color="#076c70", text_color="white")
        self._title_label = ctk.CTkLabel(header, text_color="#152637", anchor="w", justify="left",
                                         wraplength=width - 146, font=ctk.CTkFont("Segoe UI", 24, "bold"))
        self._title_label.pack(side="left", fill="x", expand=True)

        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.pack(side="bottom", fill="x", padx=20, pady=(7, 14))
        self._status = ctk.CTkLabel(footer, text="", text_color="#9d3139", height=18, anchor="w",
                                    wraplength=width - 42, justify="left")
        self._status.pack(fill="x", pady=(0, 5))
        actions = ctk.CTkFrame(footer, fg_color="transparent")
        actions.pack(fill="x")
        self._send = ctk.CTkButton(actions, text="Send", command=self._upload, width=86, height=34,
                                   fg_color="#087f82", hover_color="#076c70", text_color="white")
        self._send.pack(side="right")
        neutral = {"fg_color": "#eef4f6", "hover_color": "#e0eaef", "text_color": "#152637", "width": 70, "height": 34}
        self._close_button = ctk.CTkButton(actions, text="Close", command=self._close, **neutral)
        self._close_button.pack(side="right", padx=8)
        self._ignore = ctk.CTkButton(actions, text="Ignore", command=self._discard, **neutral)
        self._ignore.pack(side="left")

        body = ctk.CTkScrollableFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=14)
        self._report_list = ctk.CTkFrame(body, fg_color="transparent")
        self._report_buttons = []
        self._meta = ctk.CTkLabel(body, text_color="#516477", anchor="w", wraplength=width - 66, justify="left")
        self._meta.pack(fill="x", padx=6, pady=(0, 2))
        self._summary = ctk.CTkLabel(body, text_color="#152637", wraplength=width - 66, justify="left", anchor="w")
        self._summary.pack(fill="x", padx=6, pady=(0, 9))
        self._preview = ctk.CTkFrame(body, fg_color="#edf5f5", corner_radius=9, height=min(225, height // 2))
        self._preview.pack(fill="x", padx=6)
        self._preview.pack_propagate(False)
        self._image = ctk.CTkLabel(self._preview, text="", text_color="#516477")
        self._image.pack(fill="both", expand=True)
        ctk.CTkLabel(body, text="Diagnostics", text_color="#152637", anchor="w",
                     font=ctk.CTkFont("Segoe UI", 13, "bold")).pack(fill="x", padx=6, pady=(8, 0))
        self._diagnostics = ctk.CTkTextbox(body, height=126, wrap="word", fg_color="#edf5f5",
                                           text_color="#152637", font=ctk.CTkFont("Consolas", 12))
        self._diagnostics.pack(fill="x", padx=6, pady=(0, 8))
        self._photo_size = (width - 74, min(213, height // 2 - 8))
        self._show_report_list()
        self._show_report()
        self.deiconify()
        self.lift()

    def _pick_report(self, index):
        self._selected = index
        self._highlight_report()
        self._status.configure(text="")
        self._show_report()

    def _show_report_list(self):
        count = len(self._reports)
        multiple = count > 1
        self._title_label.configure(text=f"{count} bugs detected" if multiple else "Bug detected")
        if multiple:
            self._send_all.pack(side="right", before=self._title_label, padx=(8, 0))
        else:
            self._send_all.pack_forget()
        for button in self._report_buttons:
            button.destroy()
        self._report_buttons.clear()
        if multiple:
            self._report_list.pack(fill="x", before=self._meta, padx=6, pady=(0, 10))
            for index, report in enumerate(self._reports):
                title = REPORT_TITLES.get(report.get("reason"), report["category"])
                timestamp = datetime.fromtimestamp(report["created_at"]).strftime("%H:%M:%S")
                button = ctk.CTkButton(self._report_list, text=f"{index + 1}.  {title}  ·  {timestamp}",
                                       command=lambda i=index: self._pick_report(i), anchor="w", height=32,
                                       text_color="#152637", hover_color="#dceff0", border_width=1)
                button.pack(fill="x", pady=(0, 4))
                self._report_buttons.append(button)
            self._highlight_report()
        else:
            self._report_list.pack_forget()

    def _highlight_report(self):
        for index, button in enumerate(self._report_buttons):
            selected = index == self._selected
            button.configure(fg_color="#dceff0" if selected else "#f4f7f8",
                             border_color="#087f82" if selected else "#e0e8ec")

    def _show_report(self):
        report = self._reports[self._selected]
        timestamp = datetime.fromtimestamp(report["created_at"]).strftime("%Y-%m-%d %H:%M")
        self._meta.configure(text=f"{report['category']} · {timestamp}")
        summary = bug_reports.REASONS.get(report.get("reason"), "Macrorivai detected a problem.")
        if report.get("description"):
            summary += "\n" + report["description"]
        counts = report.get("counts") or {}
        for key, label in (("troops", "Troops remaining"), ("spells", "Spells remaining")):
            if isinstance(counts.get(key), int):
                summary += f"\n{label}: {counts[key]}"
        self._summary.configure(text=summary)
        self._diagnostics.configure(state="normal")
        self._diagnostics.delete("1.0", "end")
        self._diagnostics.insert("1.0", report.get("diagnostics") or "No diagnostic lines available.")
        self._diagnostics.configure(state="disabled")
        screenshot = report.get("screenshot")
        if screenshot:
            try:
                with Image.open(io.BytesIO(base64.b64decode(screenshot))) as shot:
                    image = shot.convert("RGB")
                image.thumbnail(self._photo_size, Image.Resampling.LANCZOS)
                self._image.configure(image=ctk.CTkImage(image, size=image.size), text="")
                self._image.pack(fill="both", expand=True)
                return
            except (OSError, ValueError):
                pass
        self._image.destroy()
        self._image = ctk.CTkLabel(self._preview, text="Screenshot unavailable", text_color="#516477")
        self._image.pack(fill="both", expand=True)

    def _close(self, _event=None):
        if not self._busy:
            self.destroy()

    def _discard(self):
        self._resolve(bug_reports.discard, [self._reports[self._selected]["id"]], "Discarding report…")

    def _upload(self):
        self._resolve(bug_reports.send, [self._reports[self._selected]["id"]], "Sending report…")

    def _upload_all(self):
        self._resolve(bug_reports.send, [item["id"] for item in self._reports], "Sending reports…")

    def _resolve(self, action, report_ids, message):
        if self._busy:
            return
        self._busy = True
        self._status.configure(text=message, text_color="#516477")
        controls = (self._send, self._send_all, self._close_button, self._ignore)
        for control in (*controls, *self._report_buttons):
            control.configure(state="disabled")
        result = queue.Queue()
        fallback = "Could not complete the action. The report is still saved."

        def worker():
            completed = set()
            error = ""
            for report_id in report_ids:
                try:
                    action(report_id)
                except ValueError as exc:
                    error = error or str(exc)
                except Exception:
                    error = error or fallback
                else:
                    completed.add(report_id)
            result.put((completed, error))

        def poll():
            try:
                completed, error = result.get_nowait()
            except queue.Empty:
                self.after(80, poll)
                return
            self._busy = False
            if completed:
                ordered = self._reports[self._selected:] + self._reports[:self._selected]
                self._reports = [item for item in self._reports if item["id"] not in completed]
                if not self._reports:
                    self.destroy()
                    return
                next_report = next(item for item in ordered if item["id"] not in completed)
                self._selected = self._reports.index(next_report)
                self._show_report_list()
                self._show_report()
            for control in (*controls, *self._report_buttons):
                control.configure(state="normal")
            if completed and error:
                error = f"Sent {len(completed)}. {error}"
            feedback = error or ("Report sent." if action is bug_reports.send else "")
            self._status.configure(text=feedback, text_color="#9d3139" if error else "#087f82")

        try:
            threading.Thread(target=worker, name="bug-report-review", daemon=True).start()
        except RuntimeError:
            result.put((set(), fallback))
        self.after(80, poll)
