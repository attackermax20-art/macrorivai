"""Small chooser opened by the chathead's + button."""
import customtkinter as ctk


ACCENT = "#12b8b8"
ACCENT_HOVER = "#0fa1a1"
TEXT = "#111827"
MUTED = "#667085"


class AdbPicker(ctk.CTkToplevel):
    def __init__(self, master, devices, on_select):
        super().__init__(master)
        self.on_select = on_select
        self.title("Add ADB chathead")
        self.resizable(False, False)
        self.attributes("-topmost", True)
        self.configure(fg_color="#f4f6f8")

        card = ctk.CTkFrame(self, width=390, fg_color="white", corner_radius=12)
        card.pack(fill="both", expand=True, padx=10, pady=10)
        ctk.CTkLabel(card, text="Add ADB chathead", text_color=TEXT, anchor="w",
                     font=ctk.CTkFont("Segoe UI", 17, "bold")).pack(fill="x", padx=16, pady=(14, 2))
        ctk.CTkLabel(card, text="Choose an online LDPlayer. It will get its own chathead.",
                     text_color=MUTED, anchor="w", font=ctk.CTkFont("Segoe UI", 11)).pack(
                         fill="x", padx=16, pady=(0, 10))

        if not devices:
            ctk.CTkLabel(card, text="No LDPlayer instances found.", text_color=MUTED,
                         font=ctk.CTkFont("Segoe UI", 12)).pack(padx=16, pady=20)
        for info in devices:
            self._device_row(card, info)

        ctk.CTkButton(card, text="Cancel", width=92, height=32, fg_color="transparent",
                      border_width=1, border_color="#d6dbe1", text_color=TEXT,
                      hover_color="#eef2f5", command=self.destroy).pack(anchor="e", padx=16, pady=(12, 14))
        self.bind("<Escape>", lambda _e: self.destroy())
        self.after(40, self._center)

    def _device_row(self, parent, info):
        online = bool(info.get("adb_online"))
        current = bool(info.get("current"))
        opened = bool(info.get("bot_open"))
        row = ctk.CTkFrame(parent, fg_color="#f6f8fa", corner_radius=9)
        row.pack(fill="x", padx=14, pady=3)
        ctk.CTkLabel(row, text="●" if online else "○", width=20,
                     text_color="#24b47e" if online else "#98a2b3",
                     font=ctk.CTkFont("Segoe UI", 14, "bold")).pack(side="left", padx=(9, 2), pady=8)
        labels = ctk.CTkFrame(row, fg_color="transparent")
        labels.pack(side="left", fill="x", expand=True)
        ctk.CTkLabel(labels, text=info.get("name") or info["serial"], text_color=TEXT, anchor="w",
                     font=ctk.CTkFont("Segoe UI", 12, "bold")).pack(fill="x")
        state = "Current chathead" if current else "Chathead open" if opened else "ADB online" if online else "ADB offline"
        ctk.CTkLabel(labels, text=f"{info['serial']} · {state}", text_color=MUTED, anchor="w",
                     font=ctk.CTkFont("Segoe UI", 10)).pack(fill="x")

        enabled = online and not current
        text = "Show" if opened and not current else "Add" if enabled else "Current" if current else "Offline"
        ctk.CTkButton(row, text=text, width=66, height=28, corner_radius=8,
                      fg_color=ACCENT if enabled else "#d8dde3",
                      hover_color=ACCENT_HOVER if enabled else "#d8dde3",
                      text_color="white" if enabled else MUTED,
                      state="normal" if enabled else "disabled",
                      command=lambda item=info: self._choose(item)).pack(side="right", padx=9)

    def _choose(self, info):
        self.destroy()
        self.on_select(info)

    def _center(self):
        self.update_idletasks()
        x = (self.winfo_screenwidth() - self.winfo_width()) // 2
        y = (self.winfo_screenheight() - self.winfo_height()) // 3
        self.geometry(f"+{x}+{y}")
        self.lift()
        self.focus_force()

