import json

from focus import config
from focus.logic import bring_into_view, clamp_into, in_bottom_zone, scroll_shift, shade_alpha, wrap_target

DESK = (0, 0, 1920, 1080)          # one Full HD monitor
DUAL = (-1920, 0, 1920, 1080)      # second monitor to the left


def test_shade_never_fully_dark():
    assert shade_alpha(100) == 0
    assert shade_alpha(70) == 76
    assert shade_alpha(0) == shade_alpha(30) == 178


def test_wrap_left_right_top_bottom():
    assert wrap_target(0, 500, DESK) == (1919 - 5, 500)
    assert wrap_target(1919, 500, DESK) == (5, 500)
    assert wrap_target(800, 0, DESK) == (800, 1079 - 5)
    assert wrap_target(800, 1079, DESK) == (800, 5)
    assert wrap_target(800, 500, DESK) is None


def test_wrap_axes_can_be_disabled_and_negative_coords():
    assert wrap_target(800, 0, DESK, vertical=False) is None
    assert wrap_target(-1920, 300, DUAL) == (1919 - 5, 300)


def test_clamp_lands_on_real_screen():
    assert clamp_into(5000, -50, DESK) == (1917, 2)


def test_scroll_direction_and_strength():
    assert scroll_shift(-1, 140) == -140
    assert scroll_shift(3, 140) == 420
    assert scroll_shift(0, 140) == 0


def test_bottom_zone_per_monitor():
    second = (1920, 0, 3840, 1440)  # taller monitor
    assert in_bottom_zone(1400, second, 60)
    assert not in_bottom_zone(1300, second, 60)


def test_bring_into_view():
    assert bring_into_view((-900, 100, -100, 600), DESK) == (40, 100)
    assert bring_into_view((2000, 100, 2800, 600), DESK) == (1920 - 800 - 40, 100)
    assert bring_into_view((100, 100, 900, 600), DESK) is None


def test_config_roundtrip_and_bad_values(tmp_path):
    p = tmp_path / "c.json"
    s = config.load(p)
    assert s.dim.opacity == 70
    s.dim.opacity = 40
    config.save(s, p)
    assert config.load(p).dim.opacity == 40
    p.write_text(json.dumps({"dim": {"opacity": "lots"}, "scroll": {"step": 200}}))
    s2 = config.load(p)
    assert s2.dim.opacity == 70 and s2.scroll.step == 200
    p.write_text("{broken")
    assert config.load(p).portal.enabled is False


def test_place_inside_keeps_position_when_possible():
    from focus.logic import place_inside
    area = (0, 0, 1920, 1040)                         # work area, taskbar excluded
    assert place_inside((-900, 100, -100, 600), area) == (40, 100)
    assert place_inside((100, 1200, 900, 1700), area) == (100, 1040 - 500 - 40)   # stuck below a landscape screen
    assert place_inside((0, 0, 3000, 2000), area) == (40, 40)                     # bigger than the screen


# Landscape 1920x1080 on the left, portrait 1080x1920 on the right, aligned at the top
LAND = (0, 0, 1920, 1080)
PORT = (1920, 0, 3000, 1920)


def test_portal_vertical_on_shorter_monitor():
    from focus.logic import wrap_target_monitors as wt
    mons = [LAND, PORT]
    assert wt(500, 0, mons) == (500, 1079 - 5)        # top of landscape -> its own bottom
    assert wt(500, 1079, mons) == (500, 5)            # bottom of landscape -> top
    assert wt(2400, 1919, mons) == (2400, 5)          # bottom of portrait -> top


def test_portal_horizontal_across_and_gaps():
    from focus.logic import wrap_target_monitors as wt
    mons = [LAND, PORT]
    assert wt(1919, 500, mons) is None                # inner edge: there is a monitor next to it
    assert wt(2999, 500, mons) == (5, 500)            # right of portrait -> left of landscape
    assert wt(0, 500, mons) == (2999 - 5, 500)        # left of landscape -> right of portrait
    assert wt(2999, 1500, mons) == (1920 + 5, 1500)   # low on portrait: landscape has no pixels there
    assert wt(0, 500, mons, horizontal=False) is None


def test_portal_offset_monitors_bottom_aligned():
    from focus.logic import wrap_target_monitors as wt
    land, port = (0, 840, 1920, 1920), (1920, 0, 3000, 1920)   # bottoms aligned
    assert wt(500, 840, [land, port]) == (500, 1919 - 5)
    assert wt(2400, 0, [land, port]) == (2400, 1919 - 5)


def test_top_window_per_monitor():
    from focus.logic import top_window_per_monitor
    mons = [LAND, PORT]
    wins = [(1, (2000, 100, 2900, 900)),   # top of z-order, on the portrait screen
            (2, (100, 100, 900, 700)),     # next, on the landscape screen
            (3, (200, 200, 1000, 800))]    # behind window 2
    assert top_window_per_monitor(wins, mons) == [2, 1]
    assert top_window_per_monitor(wins[:1], mons) == [None, 1]
    # a window straddling both screens counts where its centre is
    assert top_window_per_monitor([(9, (1500, 0, 2500, 800))], mons) == [None, 9]


def test_lock_needs_restore():
    from focus.logic import needs_restore
    saved = (100, 100, 900, 700)
    assert not needs_restore(saved, saved, iconic=False, zoomed=False)         # untouched
    assert needs_restore(saved, (150, 100, 950, 700), False, False)            # dragged
    assert needs_restore(saved, (100, 100, 1000, 700), False, False)           # resized
    assert needs_restore(saved, saved, iconic=False, zoomed=True)              # maximized
    assert not needs_restore(saved, (-32000, -32000, -31840, -31972), True, False)  # minimized is fine
    assert not needs_restore(saved, None, False, False)                        # window gone


def test_config_has_lock_hotkey(tmp_path):
    p = tmp_path / "c.json"
    s = config.load(p)
    assert s.hotkeys.lock_window == "<ctrl>+<alt>+l"
    config.save(s, p)
    assert json.loads(p.read_text())["hotkeys"]["lock_window"] == "<ctrl>+<alt>+l"


def test_parse_hotkey_any_layout():
    import pytest
    from focus.logic import parse_hotkey
    assert parse_hotkey("<ctrl>+<alt>+l") == (0x0003, ord("L"))
    assert parse_hotkey("<ctrl>+<shift>+f9") == (0x0006, 0x78)
    assert parse_hotkey("<win>+<alt>+5") == (0x0009, ord("5"))
    for bad in ("l", "<ctrl>+<alt>", "<ctrl>+ø", "<ctrl>+<alt>+space"):
        with pytest.raises(ValueError):
            parse_hotkey(bad)
