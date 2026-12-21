"""Background dimming with shade windows (the HazeOver approach).

A black, semi-transparent, click-through "shade" window sits directly *below* the window
that should stay bright, so everything behind it looks dimmed: every app (Chrome, games,
GPU-rendered windows) and the desktop itself. Other programs' windows are never modified.

Modes:
  • single (default): one shade over all monitors, below the active window.
  • per monitor: one shade per monitor, each below the top window on that monitor,
    so the window you last used on every screen stays bright.

Windows reports a focus change slightly *before* it raises the new window, so the shade
is placed again shortly after each change (see REPLACE_DELAYS).
"""
from __future__ import annotations

import ctypes
import logging
import threading
from ctypes import wintypes

from . import winapi as w
from .logic import shade_alpha, top_window_per_monitor

log = logging.getLogger(__name__)
CLASS_NAME = "FocusShadeWindow"
REPLACE_DELAYS = (0.03, 0.15)  # seconds after a focus change, when Windows has finished re-ordering


class Dimmer:
    def __init__(self, opacity: int, per_monitor: bool = False):
        self.alpha = shade_alpha(opacity)
        self.per_monitor = per_monitor
        self.enabled = False
        self._thread: threading.Thread | None = None
        self._tid = 0
        self._shades: list[tuple[int, tuple[int, int, int, int]]] = []  # (hwnd, area)
        self._place_lock = threading.Lock()
        self._ready = threading.Event()
        self._refs = []  # keep ctypes callbacks alive
        self._timers: list[threading.Timer] = []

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
        for t in self._timers:
            t.cancel()
        if self._thread and self._tid:
            w.user32.PostThreadMessageW(self._tid, w.WM_QUIT, 0, 0)
            self._thread.join(timeout=2)
        self._thread, self._tid = None, 0

    def set_per_monitor(self, on: bool):
        self.per_monitor = on
        if self.enabled:  # shades have a different size and count: rebuild them
            self.stop()
            self.start()

    def set_opacity(self, percent: int):
        self.alpha = shade_alpha(percent)
        for hwnd, _ in self._shades:
            w.user32.SetLayeredWindowAttributes(hwnd, 0, self.alpha, w.LWA_ALPHA)

    def refresh(self):
        if self.enabled and self._shades:
            self._place()

    def restore_all(self):
        """Kept for the Reset command: nothing to restore, other windows are never changed."""

    # ---------------------------------------------------------------- placing
    def _hide_all(self):
        for hwnd, _ in self._shades:
            w.user32.ShowWindow(hwnd, w.SW_HIDE)

    def _put_below(self, shade, area, target):
        x, y, r, b = area
        w.user32.SetWindowPos(shade, target, x, y, r - x, b - y, w.SWP_NOACTIVATE | w.SWP_SHOWWINDOW)

    def _place(self):
        with self._place_lock:
            if not self.enabled or not self._shades:
                return
            fg = w.user32.GetForegroundWindow()
            root = w.user32.GetAncestor(fg, w.GA_ROOTOWNER) if fg else None
            if not root or not w.is_app_window(root):
                self._hide_all()  # desktop, taskbar, Start menu…: nothing to highlight
                return
            if not self.per_monitor:
                shade, area = self._shades[0]
                self._put_below(shade, area, root)  # the app's own dialogs stay above it too
                return
            wins = [(h, r) for h in w.app_windows() if (r := w.window_rect(h))]
            tops = top_window_per_monitor(wins, [a for _, a in self._shades])
            for (shade, area), top in zip(self._shades, tops):
                if top:
                    self._put_below(shade, area, top)
                else:
                    w.user32.ShowWindow(shade, w.SW_HIDE)  # no window on that screen

    def _on_event(self, _hook, event, hwnd, id_object, id_child, _thread, _time):
        if not self.enabled or id_object != w.OBJID_WINDOW or id_child != 0:
            return
        try:
            self._place()
            self._timers = [t for t in self._timers if t.is_alive()]
            for delay in REPLACE_DELAYS:
                t = threading.Timer(delay, self._safe_place)
                t.daemon = True
                t.start()
                self._timers.append(t)
        except Exception:  # never let an exception escape into Windows' callback
            log.exception("dimmer event failed")

    def _safe_place(self):
        try:
            self._place()
        except Exception:
            log.exception("delayed place failed")

    # ---------------------------------------------------------------- window setup
    def _register_class(self, hinst):
        proc = w.WNDPROC(lambda h, m, wp, lp: w.user32.DefWindowProcW(h, m, wp, lp))
        self._refs.append(proc)
        wc = w.WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(w.WNDCLASSEXW)
        wc.lpfnWndProc = proc
        wc.hInstance = hinst
        wc.hbrBackground = w.gdi32.GetStockObject(w.BLACK_BRUSH)
        wc.lpszClassName = CLASS_NAME
        w.user32.RegisterClassExW(ctypes.byref(wc))  # fails harmlessly if already registered

    def _create_shade(self, hinst, area):
        ex = w.WS_EX_LAYERED | w.WS_EX_TRANSPARENT | w.WS_EX_TOOLWINDOW | w.WS_EX_NOACTIVATE
        x, y, r, b = area
        hwnd = w.user32.CreateWindowExW(ex, CLASS_NAME, "Focus shade", w.WS_POPUP,
                                        x, y, r - x, b - y, None, None, hinst, None)
        if hwnd:
            w.user32.SetLayeredWindowAttributes(hwnd, 0, self.alpha, w.LWA_ALPHA)
        return hwnd

    def _loop(self):
        self._tid = w.kernel32.GetCurrentThreadId()
        try:
            hinst = w.kernel32.GetModuleHandleW(None)
            self._register_class(hinst)
            areas = w.monitors() if self.per_monitor else [w.virtual_bounds()]
            self._shades = [(h, a) for a in areas if (h := self._create_shade(hinst, a))]
        finally:
            self._ready.set()
        if not self._shades:
            log.error("could not create shade windows")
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
        shades, self._shades = self._shades, []
        for hwnd, _ in shades:
            w.user32.DestroyWindow(hwnd)
