"""Overlays that belong on the game (loot numbers, wall labels): they are drawn on top of the screen, so they
must only be visible while LDPlayer itself is - open (not minimized) and with no other window in front of it
where the overlay sits. Otherwise they would float over whatever else you are using."""
import time
import tkinter as tk

from .. import screen

POLL_MS = 200


class GameOnly:
    """Mixin for a tk.Toplevel. present(points, seconds): stay up for `seconds` (0 = until replaced), but only be
    visible while LDPlayer shows at all of `points` (screen pixels) - hide when it is minimized or covered,
    show again when it is back."""
    _points = None
    _until = None
    _job = None

    def present(self, points, seconds=0):
        self._points = list(points)
        self._until = time.time() + seconds if seconds else None
        self._refresh()

    def _refresh(self):
        try:
            if self._job:
                self.after_cancel(self._job)
                self._job = None
            if self._points is None:
                return
            if self._until is not None and time.time() >= self._until:
                self._points = None
                self._expired()
                return
            try:
                seen = screen.shows_ldplayer(self._points)
            except Exception:
                seen = True                      # cannot tell: show it, as it always did
            if seen:
                if self.state() == "withdrawn":
                    self.deiconify()
                self.lift()
            elif self.state() != "withdrawn":
                self.withdraw()
            self._job = self.after(POLL_MS, self._refresh)
        except tk.TclError:                      # the window is gone
            pass

    def _expired(self):
        self.withdraw()
