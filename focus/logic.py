"""Pure logic, no Windows calls — easy to test anywhere."""
from __future__ import annotations

Rect = tuple[int, int, int, int]  # left, top, right, bottom


def shade_alpha(percent_visible: int) -> int:
    """Alpha of the black shade: 70 % visible → 30 % black. Clamped so the background never goes fully dark."""
    p = max(30, min(100, int(percent_visible)))
    return round((100 - p) * 255 / 100)


def wrap_target(x: int, y: int, bounds: Rect, edge: int = 1, offset: int = 5,
                horizontal: bool = True, vertical: bool = True) -> tuple[int, int] | None:
    """Where the cursor should jump to, or None if it isn't at an edge."""
    left, top, right, bottom = bounds
    right, bottom = right - 1, bottom - 1  # last real pixel
    nx, ny = x, y
    if horizontal:
        if x <= left + edge - 1:
            nx = right - offset
        elif x >= right - edge + 1:
            nx = left + offset
    if vertical:
        if y <= top + edge - 1:
            ny = bottom - offset
        elif y >= bottom - edge + 1:
            ny = top + offset
    return (nx, ny) if (nx, ny) != (x, y) else None


def _contains(r: Rect, x: int, y: int) -> bool:
    return r[0] <= x < r[2] and r[1] <= y < r[3]


def wrap_target_monitors(x: int, y: int, monitors: list[Rect], edge: int = 1, offset: int = 5,
                         horizontal: bool = True, vertical: bool = True) -> tuple[int, int] | None:
    """Cursor wrap that understands real monitor layouts (different sizes, portrait screens, offsets).

    An edge counts as a desktop edge only if one more pixel in that direction lands on no monitor.
    The cursor then appears on the opposite desktop edge in the same row (or column).
    """
    if not monitors:
        return None
    cur = next((m for m in monitors if _contains(m, x, y)), None)
    if cur is None:
        return None

    def on_screen(px, py):
        return any(_contains(m, px, py) for m in monitors)

    nx, ny = x, y
    if horizontal:
        row = [m for m in monitors if m[1] <= y < m[3]]
        if x <= cur[0] + edge - 1 and not on_screen(cur[0] - 1, y):
            nx = max(m[2] for m in row) - 1 - offset
        elif x >= cur[2] - edge and not on_screen(cur[2], y):
            nx = min(m[0] for m in row) + offset
    if vertical:
        col = [m for m in monitors if m[0] <= x < m[2]]
        if y <= cur[1] + edge - 1 and not on_screen(x, cur[1] - 1):
            ny = max(m[3] for m in col) - 1 - offset
        elif y >= cur[3] - edge and not on_screen(x, cur[3]):
            ny = min(m[1] for m in col) + offset
    return (nx, ny) if (nx, ny) != (x, y) else None


def top_window_per_monitor(windows: list[tuple[int, Rect]], monitors: list[Rect]) -> list[int | None]:
    """For each monitor, the first (top-most) window whose centre lies on it.

    `windows` must be in z-order, top first (as EnumWindows returns them).
    """
    out: list[int | None] = []
    for m in monitors:
        pick = None
        for hwnd, (l, t, r, b) in windows:
            if _contains(m, (l + r) // 2, (t + b) // 2):
                pick = hwnd
                break
        out.append(pick)
    return out


def clamp_into(x: int, y: int, rect: Rect, margin: int = 2) -> tuple[int, int]:
    left, top, right, bottom = rect
    return (min(max(x, left + margin), right - 1 - margin),
            min(max(y, top + margin), bottom - 1 - margin))


def scroll_shift(dy: int, step: int) -> int:
    """Scroll down → windows move left (negative), up → right. Bigger flicks move further."""
    if dy == 0:
        return 0
    return (-1 if dy < 0 else 1) * step * max(1, abs(int(dy)))


def in_bottom_zone(y: int, monitor: Rect, zone: int) -> bool:
    return y >= monitor[3] - zone


def place_inside(rect: Rect, area: Rect, margin: int = 40) -> tuple[int, int]:
    """Top-left that puts a window inside an area, as close to where it was as possible."""
    left, top, right, bottom = rect
    al, at, ar, ab = area
    w, h = right - left, bottom - top
    nl = min(max(left, al + margin), max(al + margin, ar - w - margin))
    nt = min(max(top, at + margin), max(at + margin, ab - h - margin))
    return nl, nt


def bring_into_view(rect: Rect, bounds: Rect, margin: int = 40) -> tuple[int, int] | None:
    """New top-left for a window that is completely off-screen, else None."""
    left, top, right, bottom = rect
    vl, vt, vr, vb = bounds
    w, h = right - left, bottom - top
    nl, nt = left, top
    if right <= vl:
        nl = vl + margin
    elif left >= vr:
        nl = vr - w - margin
    if bottom <= vt:
        nt = vt + margin
    elif top >= vb:
        nt = vb - h - margin
    return (nl, nt) if (nl, nt) != (left, top) else None


def needs_restore(saved: Rect, current: Rect | None, iconic: bool, zoomed: bool) -> bool:
    """Should a locked window be put back? Minimizing is allowed; maximizing and moving are not."""
    if iconic or current is None:
        return False
    return zoomed or tuple(current) != tuple(saved)


_MODS = {"ctrl": 0x0002, "alt": 0x0001, "shift": 0x0004, "win": 0x0008, "cmd": 0x0008}


def parse_hotkey(combo: str) -> tuple[int, int]:
    """'<ctrl>+<alt>+l' → (Windows modifier flags, virtual-key code) for RegisterHotKey.
    Uses the physical key, so it works with any keyboard layout (and AltGr layouts)."""
    mods, vk = 0, None
    for part in combo.lower().replace(" ", "").split("+"):
        name = part.strip("<>")
        if name in _MODS:
            mods |= _MODS[name]
        elif len(name) == 1 and (name.isalpha() or name.isdigit()) and name.isascii():
            vk = ord(name.upper())
        elif name.startswith("f") and name[1:].isdigit() and 1 <= int(name[1:]) <= 24:
            vk = 0x70 + int(name[1:]) - 1
        else:
            raise ValueError(f"unknown key {part!r} in hotkey {combo!r}")
    if vk is None or not mods:
        raise ValueError(f"hotkey {combo!r} needs a modifier and a key")
    return mods, vk
