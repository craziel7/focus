"""Focus: tray app that ties the three tools together."""
from __future__ import annotations

import atexit
import logging
import os
import subprocess
import sys
import threading
from pathlib import Path

from . import __version__, config
from . import winapi as w
from .dimmer import Dimmer
from .hotkeys import Hotkeys
from .portal import Portal
from .sidescroll import SideScroll, reset_into_view
from .winlock import WindowLock

log = logging.getLogger("focus")
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP_NAME = "Focus"
OPACITY_PRESETS = (85, 70, 55, 40)


# ---------------------------------------------------------------- autostart
def _launch_command() -> str:
    if getattr(sys, "frozen", False):  # the .exe built by PyInstaller
        return f'"{sys.executable}"'
    pyw = Path(sys.executable).with_name("pythonw.exe")
    return f'"{pyw if pyw.exists() else sys.executable}" -m focus'


def autostart_enabled() -> bool:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, APP_NAME)
            return True
    except OSError:
        return False


def set_autostart(on: bool) -> None:
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, APP_NAME, 0, winreg.REG_SZ, _launch_command())
        else:
            try:
                winreg.DeleteValue(k, APP_NAME)
            except FileNotFoundError:
                pass


# ---------------------------------------------------------------- icon
def make_icon(active: bool):
    """Tiny generated icon: one bright window in front of dimmed ones."""
    from PIL import Image, ImageDraw
    s = 64
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((4, 8, 40, 38), 5, fill=(90, 100, 120, 150))
    d.rounded_rectangle((24, 26, 60, 56), 5, fill=(90, 100, 120, 150))
    front = (64, 140, 255, 255) if active else (150, 155, 165, 255)
    d.rounded_rectangle((12, 16, 52, 48), 6, fill=front)
    d.rectangle((12, 16, 52, 22), fill=(255, 255, 255, 200))
    return img


# ---------------------------------------------------------------- app
class FocusApp:
    def __init__(self):
        self.s = config.load()
        self.dimmer = Dimmer(self.s.dim.opacity, self.s.dim.per_monitor)
        self.lock = WindowLock()
        self.lock.on_auto_unlock = self._on_auto_unlock
        self.lock.on_change = self._refresh_menu
        self.scroll = SideScroll(self.s.scroll.step, self.s.scroll.zone, self.lock.is_locked)
        self.portal = Portal(self.s.portal.horizontal, self.s.portal.vertical, self.s.portal.while_dragging)
        self.icon = None
        self.hotkeys = None

    # toggles -----------------------------------------------------------
    def _set(self, tool, section, on: bool):
        (tool.start if on else tool.stop)()
        section.enabled = on
        config.save(self.s)
        self._update_icon()

    def toggle_dim(self, *_):
        self._set(self.dimmer, self.s.dim, not self.dimmer.enabled)

    def toggle_scroll(self, *_):
        self._set(self.scroll, self.s.scroll, not self.scroll.enabled)

    def toggle_portal(self, *_):
        self._set(self.portal, self.s.portal, not self.portal.enabled)

    def toggle_per_monitor(self, *_):
        self.s.dim.per_monitor = not self.s.dim.per_monitor
        self.dimmer.set_per_monitor(self.s.dim.per_monitor)
        config.save(self.s)

    def toggle_portal_axis(self, axis: str):
        setattr(self.s.portal, axis, not getattr(self.s.portal, axis))
        setattr(self.portal, axis, getattr(self.s.portal, axis))  # takes effect immediately
        config.save(self.s)

    def set_opacity(self, pct: int):
        self.s.dim.opacity = pct
        self.dimmer.set_opacity(pct)
        config.save(self.s)

    def reset(self, *_):
        self.dimmer.restore_all()
        moved = reset_into_view(self.lock)
        if self.dimmer.enabled:
            self.dimmer.refresh()
        self._notify(f"Windows restored. {moved} brought back on screen.")

    # window lock ---------------------------------------------------------
    def _notify(self, text: str):
        if self.icon:
            try:
                self.icon.notify(text, APP_NAME)
            except Exception:
                log.exception("notify failed")

    def toggle_lock_active(self, *_):
        hwnd = w.user32.GetForegroundWindow()
        root = w.user32.GetAncestor(hwnd, w.GA_ROOTOWNER) if hwnd else None
        if not root or not w.is_app_window(root):
            self._notify("Click the window you want to lock first, then press the hotkey.")
            return
        title = w.window_title(root)
        locked = self.lock.toggle(root)
        self._notify(f"🔒 Locked: {title}" if locked else f"🔓 Unlocked: {title}")
        self._refresh_menu()

    def _on_auto_unlock(self, title: str):
        self._notify(f"Unlocked “{title}”: the app keeps moving itself.")
        self._refresh_menu()

    def _unlock(self, hwnd):
        self.lock.unlock(hwnd)
        self._refresh_menu()

    def unlock_all(self, *_):
        self.lock.unlock_all()
        self._refresh_menu()

    def _refresh_menu(self):
        if self.icon:
            try:
                self.icon.update_menu()
            except Exception:
                log.exception("menu update failed")

    def toggle_autostart(self, *_):
        set_autostart(not autostart_enabled())

    def open_settings(self, *_):
        config.save(self.s)
        os.startfile(config.config_path())  # noqa: S606 - opens in the default editor

    def quit(self, *_):
        self.shutdown()
        if self.icon:
            self.icon.stop()

    def shutdown(self):
        for tool in (self.dimmer, self.scroll, self.portal, self.lock):
            try:
                tool.stop()
            except Exception:
                log.exception("stop failed")
        if self.hotkeys:
            self.hotkeys.stop()
            self.hotkeys = None

    # tray --------------------------------------------------------------
    def _update_icon(self):
        if self.icon:
            self.icon.icon = make_icon(self.dimmer.enabled or self.scroll.enabled or self.portal.enabled)

    def _menu(self):
        import pystray
        from pystray import MenuItem as Item, Menu
        hk = self.s.hotkeys

        def pretty(combo: str) -> str:
            return combo.replace("<", "").replace(">", "").title()

        def opacity_item(p):
            return Item(f"{p}% visible", lambda *_: self.set_opacity(p),
                        checked=lambda _i: self.s.dim.opacity == p, radio=True)

        return Menu(
            Item(f"Focus {__version__}", None, enabled=False),
            Menu.SEPARATOR,
            Item(f"Dim background windows\t{pretty(hk.toggle_dim)}", self.toggle_dim,
                 checked=lambda _i: self.dimmer.enabled, default=True),
            Item("Dim strength", Menu(*[opacity_item(p) for p in OPACITY_PRESETS])),
            Item("One bright window per monitor", self.toggle_per_monitor,
                 checked=lambda _i: self.s.dim.per_monitor),
            Item(f"Side-scroll windows\t{pretty(hk.toggle_scroll)}", self.toggle_scroll,
                 checked=lambda _i: self.scroll.enabled),
            Item(f"Cursor portal\t{pretty(hk.toggle_portal)}", self.toggle_portal,
                 checked=lambda _i: self.portal.enabled),
            Item("Portal directions", Menu(
                Item("Left ↔ right", lambda *_: self.toggle_portal_axis("horizontal"),
                     checked=lambda _i: self.s.portal.horizontal),
                Item("Top ↔ bottom", lambda *_: self.toggle_portal_axis("vertical"),
                     checked=lambda _i: self.s.portal.vertical))),
            Menu.SEPARATOR,
            Item("Locked windows", Menu(self._lock_items)),
            Item(f"Reset all windows\t{pretty(hk.reset)}", self.reset),
            Item("Start with Windows", self.toggle_autostart, checked=lambda _i: autostart_enabled()),
            Item("Open settings file", self.open_settings),
            Menu.SEPARATOR,
            Item("Quit", self.quit),
        ), pystray

    def _lock_items(self):
        from pystray import MenuItem as Item, Menu
        hk = self.s.hotkeys.lock_window.replace("<", "").replace(">", "").title()
        locked = self.lock.locked()
        if not locked:
            return (Item(f"None. Press {hk} on a window to lock it", None, enabled=False),)
        items = [Item(f"🔒 {title[:50]}", (lambda h: lambda *_: self._unlock(h))(hwnd)) for hwnd, title in locked]
        return (*items, Menu.SEPARATOR,
                Item("Click a window above to unlock it", None, enabled=False),
                Item("Unlock all", self.unlock_all))

    def run(self):
        w.enable_dpi_awareness()
        atexit.register(self.shutdown)  # windows get restored even on unexpected exit
        for tool, sec in ((self.dimmer, self.s.dim), (self.scroll, self.s.scroll), (self.portal, self.s.portal)):
            if sec.enabled:
                tool.start()
        hk = self.s.hotkeys
        self.hotkeys = Hotkeys({hk.toggle_dim: self.toggle_dim, hk.toggle_scroll: self.toggle_scroll,
                                hk.toggle_portal: self.toggle_portal, hk.reset: self.reset,
                                hk.lock_window: self.toggle_lock_active})
        self.hotkeys.start()
        menu, pystray = self._menu()
        self.icon = pystray.Icon(APP_NAME, make_icon(False), "Focus", menu)
        self._update_icon()
        if self.hotkeys.failed:
            threading.Timer(3, lambda: self._notify(
                "These shortcuts are used by another program: " + ", ".join(self.hotkeys.failed)
                + ". Change them in Open settings file.")).start()
        self.icon.run()


def main():
    log_dir = config.config_path().parent
    log_dir.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=log_dir / "focus.log", level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if not w.IS_WINDOWS:
        sys.exit("Focus runs on Windows only.")
    if not w.single_instance():
        subprocess.run(["msg", "*", "Focus is already running (see the tray, near the clock)."], check=False)
        return
    FocusApp().run()
