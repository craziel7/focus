"""Global hotkeys through Windows' own RegisterHotKey.

Windows matches the physical key, so the shortcuts work with every keyboard layout
(Bulgarian, US-International, AltGr layouts...) and the key press isn't typed into the window.
"""
from __future__ import annotations

import ctypes
import logging
import threading
from ctypes import wintypes

from . import winapi as w
from .logic import parse_hotkey

log = logging.getLogger(__name__)
WM_HOTKEY = 0x0312
MOD_NOREPEAT = 0x4000


class Hotkeys:
    def __init__(self, bindings: dict):
        self.bindings = list(bindings.items())  # [(combo, callback)]
        self.failed: list[str] = []
        self._thread: threading.Thread | None = None
        self._tid = 0
        self._ready = threading.Event()

    def start(self):
        self._thread = threading.Thread(target=self._loop, name="hotkeys", daemon=True)
        self._thread.start()
        self._ready.wait(2)

    def stop(self):
        if self._thread and self._tid:
            w.user32.PostThreadMessageW(self._tid, w.WM_QUIT, 0, 0)
            self._thread.join(timeout=2)
        self._thread, self._tid = None, 0

    def _loop(self):
        self._tid = w.kernel32.GetCurrentThreadId()
        actions = {}
        for i, (combo, cb) in enumerate(self.bindings, start=1):
            try:
                mods, vk = parse_hotkey(combo)
            except ValueError:
                log.exception("bad hotkey")
                self.failed.append(combo)
                continue
            if w.user32.RegisterHotKey(None, i, mods | MOD_NOREPEAT, vk):
                actions[i] = cb
            else:  # usually: another program already uses this shortcut
                log.warning("hotkey %s is taken by another program", combo)
                self.failed.append(combo)
        self._ready.set()
        msg = wintypes.MSG()
        while w.user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY and msg.wParam in actions:
                threading.Thread(target=self._run, args=(actions[msg.wParam],), daemon=True).start()
        for i in actions:
            w.user32.UnregisterHotKey(None, i)

    @staticmethod
    def _run(cb):
        try:
            cb()
        except Exception:
            log.exception("hotkey action failed")
