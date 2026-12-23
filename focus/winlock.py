"""Lock a window in place: it can't be moved or resized until you unlock it.

Windows has no "don't move" switch for other programs' windows, so Focus watches the locked
windows and puts them straight back when anything moves them: dragging the title bar,
resizing, Aero Snap, Win+arrow keys, maximizing, or the app itself. Minimizing is allowed.

Hooks are set only for the processes/threads that own locked windows, so nothing runs
while no window is locked.
"""
from __future__ import annotations

import ctypes
import logging
import threading
import time
from ctypes import wintypes

from . import winapi as w
from .logic import needs_restore

log = logging.getLogger(__name__)
WM_REHOOK = 0x8000 + 1          # WM_APP + 1: rebuild hooks after the locked set changed
MAX_RESTORES_PER_SEC = 15
PRUNE_EVERY_MS = 2000          # also check for closed windows every 2 s, in case no event came       # an app that fights back gets unlocked instead of flickering forever


class WindowLock:
    def __init__(self):
        self._locked: dict[int, tuple[tuple[int, int, int, int], str]] = {}  # hwnd -> (rect, title)
        self._dragging: set[int] = set()
        self._restores: dict[int, list[float]] = {}
        self._lock = threading.RLock()
        self._thread: threading.Thread | None = None
        self._tid = 0
        self._ready = threading.Event()
        self._refs = []
        self.on_auto_unlock = None  # callback(title) when an app kept fighting the lock
        self.on_change = None       # callback() when a locked window closed and left the list

    # ---------------------------------------------------------------- public
    def is_locked(self, hwnd) -> bool:
        return hwnd in self._locked

    def locked(self) -> list[tuple[int, str]]:
        with self._lock:
            return [(h, t) for h, (_, t) in self._locked.items()]

    def toggle(self, hwnd) -> bool:
        """Lock the window, or unlock it if it's already locked. Returns the new state."""
        with self._lock:
            if hwnd in self._locked:
                self._remove(hwnd)
                return False
            rect = w.window_rect(hwnd)
            if not rect:
                return False
            if w.user32.IsZoomed(hwnd):
                w.user32.ShowWindow(hwnd, w.SW_RESTORE)  # lock the normal size, not "maximized"
                rect = w.window_rect(hwnd) or rect
            self._locked[hwnd] = (rect, w.window_title(hwnd))
        self._rehook()
        return True

    def unlock(self, hwnd):
        with self._lock:
            self._remove(hwnd)
        self._rehook()

    def unlock_all(self):
        with self._lock:
            self._locked.clear()
            self._dragging.clear()
        self._rehook()

    def move_to(self, hwnd, x: int, y: int):
        """Move a locked window on purpose (used by Reset) and keep it locked there."""
        with self._lock:
            rect, title = self._locked[hwnd]
            new = (x, y, x + rect[2] - rect[0], y + rect[3] - rect[1])
            self._locked[hwnd] = (new, title)
        self._apply(hwnd, new)

    def stop(self):
        if self._thread and self._tid:
            w.user32.PostThreadMessageW(self._tid, w.WM_QUIT, 0, 0)
            self._thread.join(timeout=2)
        self._thread, self._tid = None, 0

    # ---------------------------------------------------------------- internals
    def _remove(self, hwnd):
        self._locked.pop(hwnd, None)
        self._dragging.discard(hwnd)
        self._restores.pop(hwnd, None)

    def _prune(self):
        """Forget windows that were closed (also when their whole program exited)."""
        with self._lock:
            gone = [h for h in self._locked if not w.user32.IsWindow(h)]
            for h in gone:
                self._remove(h)
        if gone:
            self._rehook()
            if self.on_change:
                self.on_change()

    def _rehook(self):
        if not self._thread or not self._thread.is_alive():
            self._ready.clear()
            self._thread = threading.Thread(target=self._loop, name="winlock", daemon=True)
            self._thread.start()
            self._ready.wait(2)
        if self._tid:
            w.user32.PostThreadMessageW(self._tid, WM_REHOOK, 0, 0)

    @staticmethod
    def _apply(hwnd, rect):
        x, y, r, b = rect
        w.user32.SetWindowPos(hwnd, None, x, y, r - x, b - y,
                              w.SWP_NOZORDER | w.SWP_NOACTIVATE | w.SWP_ASYNCWINDOWPOS)  # never wait on a hung app

    def _restore(self, hwnd):
        with self._lock:
            entry = self._locked.get(hwnd)
            if not entry or hwnd in self._dragging:
                return
            saved, title = entry
            if not w.user32.IsWindow(hwnd):
                self._remove(hwnd)
                return
            iconic = bool(w.user32.IsIconic(hwnd))
            zoomed = bool(w.user32.IsZoomed(hwnd))
            if not needs_restore(saved, w.window_rect(hwnd), iconic, zoomed):
                return
            now = time.monotonic()
            recent = [t for t in self._restores.get(hwnd, []) if now - t < 1.0] + [now]
            self._restores[hwnd] = recent
            if len(recent) > MAX_RESTORES_PER_SEC:
                log.warning("unlocking %r: the app keeps moving it", title)
                self._remove(hwnd)
                if self.on_auto_unlock:
                    self.on_auto_unlock(title)
                return
        if zoomed:
            w.user32.ShowWindow(hwnd, w.SW_RESTORE)
        self._apply(hwnd, saved)

    def _on_event(self, _hook, event, hwnd, id_object, id_child, _thread, _time):
        if id_object != w.OBJID_WINDOW or id_child != 0 or hwnd not in self._locked:
            return
        try:
            if event == w.EVENT_SYSTEM_MOVESIZESTART:
                self._dragging.add(hwnd)
                w.user32.PostMessageW(hwnd, w.WM_CANCELMODE, 0, 0)  # end the drag right away
            elif event == w.EVENT_SYSTEM_MOVESIZEEND:
                self._dragging.discard(hwnd)
                self._restore(hwnd)
            elif event == w.EVENT_OBJECT_DESTROY:
                self._prune()
            else:  # EVENT_OBJECT_LOCATIONCHANGE
                self._restore(hwnd)
        except Exception:  # never let an exception escape into Windows' callback
            log.exception("lock event failed")

    def _loop(self):
        self._tid = w.kernel32.GetCurrentThreadId()
        proc = w.WINEVENTPROC(self._on_event)
        self._refs.append(proc)
        hooks: list = []
        msg = wintypes.MSG()
        w.user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)  # create this thread's message queue
        self._ready.set()

        def rehook():
            for h in hooks:
                if h:
                    w.user32.UnhookWinEvent(h)
            hooks.clear()
            with self._lock:
                owners = {w.window_owner_ids(h) for h in self._locked}
            for pid, tid in owners:
                if not tid:  # window already gone; (0, 0) would mean "every process"
                    continue
                for lo, hi in ((w.EVENT_SYSTEM_MOVESIZESTART, w.EVENT_SYSTEM_MOVESIZEEND),
                               (w.EVENT_OBJECT_DESTROY, w.EVENT_OBJECT_DESTROY),
                               (w.EVENT_OBJECT_LOCATIONCHANGE, w.EVENT_OBJECT_LOCATIONCHANGE)):
                    hooks.append(w.user32.SetWinEventHook(lo, hi, None, proc, pid, tid, w.WINEVENT_OUTOFCONTEXT))

        rehook()
        timer = w.user32.SetTimer(None, 0, PRUNE_EVERY_MS, None)
        while w.user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_REHOOK:
                rehook()
                continue
            if msg.message == w.WM_TIMER:
                try:
                    self._prune()
                except Exception:
                    log.exception("prune failed")
                continue
            w.user32.TranslateMessage(ctypes.byref(msg))
            w.user32.DispatchMessageW(ctypes.byref(msg))
        if timer:
            w.user32.KillTimer(None, timer)
        for h in hooks:
            if h:
                w.user32.UnhookWinEvent(h)
