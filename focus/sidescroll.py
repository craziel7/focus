"""Scroll the wheel at the bottom edge of any monitor to slide all windows sideways."""
from __future__ import annotations

import logging
import queue
import threading
import time

from . import winapi as w
from .logic import in_bottom_zone, place_inside, scroll_shift

log = logging.getLogger(__name__)


class SideScroll:
    def __init__(self, step: int, zone: int, is_locked=lambda _h: False):
        self.step, self.zone = step, zone
        self.is_locked = is_locked  # locked windows stay where they are
        self.enabled = False
        self._q: queue.Queue[int] = queue.Queue()
        self._listener = None
        self._worker: threading.Thread | None = None

    def start(self):
        if self._listener:
            return
        from pynput import mouse
        self.enabled = True
        self._worker = threading.Thread(target=self._work, name="sidescroll", daemon=True)
        self._worker.start()
        self._listener = mouse.Listener(on_scroll=self._on_scroll)
        self._listener.start()

    def stop(self):
        self.enabled = False
        if self._listener:
            self._listener.stop()
            self._listener = None
        self._q.put(0)  # wake the worker so it can exit

    def _on_scroll(self, x, y, _dx, dy):
        # runs inside the mouse hook: do as little as possible here
        if self.enabled and dy and in_bottom_zone(y, w.monitor_rect_at(x, y), self.zone):
            self._q.put(scroll_shift(dy, self.step))

    def _work(self):
        while self.enabled:
            dx = self._q.get()
            time.sleep(0.01)  # let a fast flick accumulate into one smooth move
            while not self._q.empty():
                dx += self._q.get_nowait()
            if dx and self.enabled:
                try:
                    shift_all(dx, self.is_locked)
                except Exception:
                    log.exception("shift failed")


def shift_all(dx: int, is_locked=lambda _h: False):
    wins = [(h, w.window_rect(h)) for h in w.app_windows()
            if not w.user32.IsZoomed(h) and not is_locked(h)]
    wins = [(h, r) for h, r in wins if r]
    if not wins:
        return
    hdwp = w.user32.BeginDeferWindowPos(len(wins))
    flags = w.SWP_NOSIZE | w.SWP_NOZORDER | w.SWP_NOACTIVATE
    for hwnd, (left, top, _r, _b) in wins:
        if hdwp:
            hdwp = w.user32.DeferWindowPos(hdwp, hwnd, None, left + dx, top, 0, 0, flags)
    if hdwp:
        w.user32.EndDeferWindowPos(hdwp)


def reset_into_view(lock=None) -> int:
    """Pull back any window that isn't on any monitor — off-screen or in a gap
    between monitors of different sizes (e.g. beside a portrait screen). Returns how many moved."""
    moved = 0
    for hwnd in w.app_windows():
        r = w.window_rect(hwnd)
        if not r or w.visible_on_any_monitor(r):
            continue
        target = place_inside(r, w.nearest_work_area(r))
        if target != (r[0], r[1]) and lock is not None and lock.is_locked(hwnd):
            lock.move_to(hwnd, *target)  # stays locked, at its new on-screen spot
            moved += 1
        elif target != (r[0], r[1]):
            hdwp = w.user32.BeginDeferWindowPos(1)
            hdwp = w.user32.DeferWindowPos(hdwp, hwnd, None, target[0], target[1], 0, 0,
                                           w.SWP_NOSIZE | w.SWP_NOZORDER | w.SWP_NOACTIVATE)
            w.user32.EndDeferWindowPos(hdwp)
            moved += 1
    return moved
