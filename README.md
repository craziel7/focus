# Focus
![Focus dims everything behind the active window](docs/demo.gif)
**Four small superpowers for your Windows desktop, in one tray app.**

| | |
|---|---|
| **Dim background windows** | Only the window you're working in stays bright. Everything else fades back. With two screens you can keep one window bright on each. |
| **Side-scroll your desktop** | Scroll the wheel at the bottom edge of a monitor and all windows slide left or right, like a giant canvas. |
| **Cursor portal** | Leave the left edge of your screen, appear on the right. Pac-Man for your mouse. |
| **Lock a window in place** | Press `Ctrl+Alt+L` and the window can't be dragged, resized, snapped or maximized until you unlock it. Minimizing still works. |

Free and open source (MIT). Windows 10 and 11.

## Download

Grab **Focus.exe** from the [latest release](../../releases/latest) and run it. No installer.
A small icon appears in the tray next to the clock. Right-click it for everything.

> Windows SmartScreen may warn about an unknown app the first time, because the file isn't signed.
> Click **More info → Run anyway**, or build it yourself from source (below).

## Hotkeys

| Shortcut | Action |
|---|---|
| `Ctrl+Alt+F` | Dimming on/off |
| `Ctrl+Alt+S` | Side-scroll on/off |
| `Ctrl+Alt+W` | Cursor portal on/off |
| `Ctrl+Alt+L` | Lock / unlock the active window's position and size |
| `Ctrl+Alt+R` | Reset: every window fully visible and back on screen |

Shortcuts work with any keyboard layout. Change them, and everything else, in **tray menu → Open settings file**
(`%APPDATA%\Focus\config.json`), then restart Focus.

## Safe by design

- Dimming draws one soft, click-through shade **behind** the active window. Other apps' windows are never changed,
  so it works with everything (Chrome, games, video players) and nothing can be left half-transparent.
- Dimming never goes below 30% visibility, so the background never goes dark.
- **Reset** (`Ctrl+Alt+R`) pulls any window that slid off-screen back into view.
- Locked windows are listed in **tray menu → Locked windows**; click one to unlock it. Side-scroll leaves them where they are.
  If an app keeps moving its own window, Focus unlocks it rather than fighting it.
- Event-driven: about 0% CPU while idle. Works with multiple monitors and high-DPI scaling.
- No network access, no telemetry. A log is kept locally in `%APPDATA%\Focus\focus.log`.

## Build from source

```bat
git clone https://github.com/craziel7/focus
cd focus
build.bat          :: tests, then dist\Focus.exe
```

Or run without building: `pip install -r requirements.txt` then `pythonw -m focus`.

Pushing a tag such as `v1.0.1` makes GitHub Actions build `Focus.exe` on Windows and attach it to a release.

## Project layout

```
focus/
  app.py         tray menu, hotkeys, start with Windows
  dimmer.py      background dimming (WinEvent hooks, exact restore)
  sidescroll.py  wheel-at-the-bottom window sliding
  portal.py      cursor wrap-around
  winapi.py      all Win32 calls (ctypes)
  logic.py       pure math, unit-tested on any OS
  config.py      JSON settings
tests/           pytest
```

## License

MIT. Made by [@craziel7](https://github.com/craziel7).
