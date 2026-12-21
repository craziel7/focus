"""Cursor portal: leave one edge of the desktop, come back on the opposite one."""
from __future__ import annotations

import logging
import threading
import time

from . import winapi as w
from .logic import clamp_into, wrap_target_monitors

log = logging.getLogger(__name__)


class Portal:
    def __init__(self, horizontal: bool, vertical: bool, while_dragging: bool):
        self.horizontal, self.vertical, self.while_dragging = horizontal, vertical, while_dragging
        self.enabled = False
        self._thread: threading.Thread | None = None

    def start(self):
        if self._thread:
            return
        self.enabled = True
        self._thread = threading.Thread(target=self._loop, name="portal", daemon=True)
        self._thread.start()

    def stop(self):
        self.enabled = False
        if self._thread:
            self._thread.join(timeout=1)
        self._thread = None

    def _loop(self):
        mons, refreshed = w.monitors(), time.monotonic()
        while self.enabled:
            try:
                if time.monotonic() - refreshed > 2:  # monitors can be plugged in, unplugged or rotated
                    mons, refreshed = w.monitors(), time.monotonic()
                x, y = w.cursor_pos()
                target = wrap_target_monitors(x, y, mons, horizontal=self.horizontal, vertical=self.vertical)
                if target and (self.while_dragging or not w.mouse_button_down()):
                    # with monitors of different sizes the far edge may be a gap: land on a real screen
                    tx, ty = clamp_into(*target, w.monitor_rect_at(*target))
                    w.user32.SetCursorPos(tx, ty)
                    time.sleep(0.05)
                else:
                    time.sleep(0.004)
            except Exception:
                log.exception("portal tick failed")
                time.sleep(0.5)
