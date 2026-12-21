"""Background dimming with a single shade window (the HazeOver approach).

One black, semi-transparent, click-through window covers the whole desktop and is kept
directly *below* the active window. Everything behind the active window looks dimmed:
every app (Chrome, games, video players, GPU-rendered windows), and the desktop itself.

Other programs' windows are never modified, so there is nothing to restore and nothing
can be left half-transparent if Focus crashes.
"""
from __future__ import annotations

import ctypes
import logging
import threading
from ctypes import wintypes

from . import winapi as w
from .logic import shade_alpha

log = logging.getLogger(__name__)
CLASS_NAME = "FocusShadeWindow"


class Dimmer:
    def __init__(self, opacity: int):
        self.alpha = shade_alpha(opacity)
        self.enabled = False
        self._thread: threading.Thread | None = None
        self._tid = 0
        self._shade = None
        self._ready = threading.Event()
        self._refs = []  # keep ctypes callbacks alive

    # ---------------------------------------------------------------- public
    def start(self):
        if self._thread:
            return
        self.enabled = True
        self._ready.clear()
        self._thread = threading.Thread(target=self._loop, name="dimmer", daemon=True)
        self._thread.start()
        self._ready.wait(2)

    def stop(self):
        self.enabled = False
        if self._thread and self._tid:
            w.user32.PostThreadMessageW(self._tid, w.WM_QUIT, 0, 0)
            self._thread.join(timeout=2)
        self._thread, self._tid = None, 0

    def set_opacity(self, percent: int):
        self.alpha = shade_alpha(percent)
        if self._shade:
            w.user32.SetLayeredWindowAttributes(self._shade, 0, self.alpha, w.LWA_ALPHA)

    def refresh(self):
        if self.enabled and self._shade:
            self._place()

    def restore_all(self):
        """Kept for the Reset command: nothing to restore, other windows are never changed."""

    # ---------------------------------------------------------------- internals
    def _place(self):
        fg = w.user32.GetForegroundWindow()
        root = w.user32.GetAncestor(fg, w.GA_ROOTOWNER) if fg else None
        if not root or not w.is_app_window(root):
            w.user32.ShowWindow(self._shade, w.SW_HIDE)  # desktop, taskbar, Start menu…: no shade
            return
        x, y, r, b = w.virtual_bounds()
        # insert the shade right below the active app; its own dialogs stay above it too
        w.user32.SetWindowPos(self._shade, root, x, y, r - x, b - y,
                              w.SWP_NOACTIVATE | w.SWP_SHOWWINDOW)

    def _on_event(self, _hook, event, hwnd, id_object, id_child, _thread, _time):
        if not self.enabled or id_object != w.OBJID_WINDOW or id_child != 0:
            return
        try:
            self._place()
        except Exception:  # never let an exception escape into Windows' callback
            log.exception("dimmer event failed")

    def _create_shade(self):
        hinst = w.kernel32.GetModuleHandleW(None)
        proc = w.WNDPROC(lambda h, m, wp, lp: w.user32.DefWindowProcW(h, m, wp, lp))
        self._refs.append(proc)
        wc = w.WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(w.WNDCLASSEXW)
        wc.lpfnWndProc = proc
        wc.hInstance = hinst
        wc.hbrBackground = w.gdi32.GetStockObject(w.BLACK_BRUSH)
        wc.lpszClassName = CLASS_NAME
        w.user32.RegisterClassExW(ctypes.byref(wc))  # fails harmlessly if already registered
        ex = w.WS_EX_LAYERED | w.WS_EX_TRANSPARENT | w.WS_EX_TOOLWINDOW | w.WS_EX_NOACTIVATE
        x, y, r, b = w.virtual_bounds()
        hwnd = w.user32.CreateWindowExW(ex, CLASS_NAME, "Focus shade", w.WS_POPUP,
                                        x, y, r - x, b - y, None, None, hinst, None)
        w.user32.SetLayeredWindowAttributes(hwnd, 0, self.alpha, w.LWA_ALPHA)
        return hwnd

    def _loop(self):
        self._tid = w.kernel32.GetCurrentThreadId()
        try:
            self._shade = self._create_shade()
        finally:
            self._ready.set()
        if not self._shade:
            log.error("could not create shade window")
            return
        proc = w.WINEVENTPROC(self._on_event)
        self._refs.append(proc)
        flags = w.WINEVENT_OUTOFCONTEXT | w.WINEVENT_SKIPOWNPROCESS
        hooks = [w.user32.SetWinEventHook(e, e, None, proc, 0, 0, flags)
                 for e in (w.EVENT_SYSTEM_FOREGROUND, w.EVENT_SYSTEM_MINIMIZEEND)]
        self._place()
        msg = wintypes.MSG()
        while w.user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            w.user32.TranslateMessage(ctypes.byref(msg))
            w.user32.DispatchMessageW(ctypes.byref(msg))
        for h in hooks:
            if h:
                w.user32.UnhookWinEvent(h)
        w.user32.DestroyWindow(self._shade)
        self._shade = None
