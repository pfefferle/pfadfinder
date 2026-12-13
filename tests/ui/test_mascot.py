from PIL import Image

from pfadfinder.ui import mascot, views
from tests.ui.fixtures import STATUS_DRIVE

IDLE = {**STATUS_DRIVE, "mode": None, "running": False, "sources": {}, "counts": {}, "fix": None}


def test_every_mood_is_three_rows_of_five_and_looks_different():
    faces = {m: mascot.rows(m) for m in mascot.MOODS}
    for rows in faces.values():
        assert [len(r) for r in rows] == [5, 5, 5]
        assert rows[0].endswith("mmm~") and rows[2] == "(   )"  # cap and tail never change; no medals yet
        assert rows[1][2] == "_"                                # the mouth
    assert len({tuple(rows) for rows in faces.values()}) == len(mascot.MOODS)
    assert mascot.rows("idle") == [" mmm~", "(o_o)", "(   )"]
    signs = [mascot.rows(m)[0][0] for m in ("search", "found", "sleep", "error")]
    assert signs == ["?", "!", "z", "%"]                        # the sign is left of the cap


def test_mood_follows_the_logger():
    assert mascot.mood(IDLE, None)[0] == "idle"
    assert mascot.mood({**STATUS_DRIVE, "fix": None}, None)[0] == "search"
    assert mascot.mood(STATUS_DRIVE, 2)[0] == "found"
    assert mascot.mood(STATUS_DRIVE, 30) == ("idle", "on the trail.")
    assert mascot.mood(STATUS_DRIVE, None)[0] == "idle"  # nothing new seen yet: not asleep
    assert mascot.mood(STATUS_DRIVE, 121)[0] == "sleep"


def test_mood_error_wins():
    assert mascot.mood({**STATUS_DRIVE, "alert": "gps: gpsd connection lost"}, 2)[0] == "error"
    broken = {**STATUS_DRIVE, "sources": {"wifi": {"device": "wlan0", "state": "error", "error": "gone"}}}
    assert mascot.mood(broken, 2)[0] == "error"
    assert mascot.mood({**IDLE, "alert": "config: not loaded"}, None)[0] == "error"


def test_sky_and_mesh_do_not_wait_for_a_fix():
    sky = {**STATUS_DRIVE, "mode": "sky", "fix": None, "sources": {"adsb": {"state": "running"}}}
    assert mascot.mood(sky, 30)[0] == "idle"


def _runs(frames):
    """[(face, how many frames in a row), ...]"""
    out = []
    for f in frames:
        if out and out[-1][0] == f:
            out[-1][1] += 1
        else:
            out.append([f, 1])
    return [(f, n) for f, n in out]


def test_looking_around_is_mostly_ahead_with_short_blinks_and_varied_glances():
    for name, ahead, sides, blink in (("idle", "idle", {"left", "right"}, "blink"),
                                      ("search", "search", {"search-left", "search-right"}, "search-blink")):
        script = mascot.GLANCES[name]
        assert set(script) == {ahead, blink, *sides}
        runs = _runs(script)
        assert all(n == 1 for face, n in runs if face == blink)             # a blink is one frame
        assert all(2 <= n <= 4 for face, n in runs if face in sides)        # a glance is held, not flickered
        assert len({n for face, n in runs if face == ahead}) >= 3           # the pauses are not all the same
        assert script.count(ahead) > len(script) / (2 if name == "idle" else 3)  # calm: mostly ahead; searching: less
        for (a, _), (b, _) in zip(runs, runs[1:]):
            assert not (a in sides and b in sides)                          # from one side to the other via a blink or ahead
    assert max(n for f, n in _runs(mascot.GLANCES["search"]) if f == "search") < \
        max(n for f, n in _runs(mascot.GLANCES["idle"]) if f == "idle")     # without a fix it is busier


def test_looks_around_when_it_gets_a_beat():
    script = mascot.GLANCES["idle"]
    assert [mascot.mood(STATUS_DRIVE, 30, beat=b)[0] for b in range(len(script))] == script
    assert [mascot.mood(IDLE, None, beat=b)[0] for b in range(10)] == script[:10]
    assert mascot.mood(STATUS_DRIVE, 30, beat=len(script))[0] == script[0]  # and round again
    sky = mascot.GLANCES["search"]
    assert [mascot.mood({**STATUS_DRIVE, "fix": None}, None, beat=b)[0] for b in range(10)] == sky[:10]
    assert mascot.rows("left")[1] == "(O_o)" and mascot.rows("right")[1] == "(o_O)"  # the eyes stay in place
    assert mascot.rows("search-blink") == ["?mmm~", "(-_-)", "(   )"]  # still asking for satellites


def test_holds_still_without_a_beat_and_in_the_other_moods():
    assert mascot.mood(STATUS_DRIVE, 30)[0] == "idle"
    for beat in range(8):
        assert mascot.mood(STATUS_DRIVE, 2, beat=beat)[0] == "found"
        assert mascot.mood(STATUS_DRIVE, 500, beat=beat)[0] == "sleep"
        assert mascot.mood({**STATUS_DRIVE, "alert": "x"}, 2, beat=beat)[0] == "error"


def test_lines_rotate_and_differ_between_idle_and_running():
    said = [mascot.mood(STATUS_DRIVE, 30, tick=t)[1] for t in range(len(mascot.LINES["trail"]) + 1)]
    assert said[:-1] == mascot.LINES["trail"] and said[-1] == said[0]
    assert mascot.mood(IDLE, None)[1] in mascot.LINES["off"]


def test_every_line_fits_left_of_the_scout():
    for lines in mascot.LINES.values():
        assert len(lines) >= 2
        for text in lines:
            assert len(text) <= views.SIDE_COLS, text


def test_medals_are_earned_per_kind_bronze_silver_gold():
    assert mascot.medals(None) == mascot.medals({}) == (0, 0, 0)
    assert mascot.medals({"WIFI": 99}) == (0, 0, 0)
    assert mascot.medals({"WIFI": 100}) == (1, 0, 0)
    assert mascot.medals({"WIFI": 1000, "BLE": 60, "BT": 40}) == (2, 1, 0)   # Bluetooth counts BLE and classic
    assert mascot.medals({"WIFI": 10000, "AIRCRAFT": 999, "MESH_NODE": 1}) == (3, 0, 2)
    assert mascot.rows("idle", (3, 0, 2))[2] == "(^ ^)"
    assert mascot.rows("idle", (1, 1, 1))[2] == "(^^^)"


def test_draw_colors_the_cap_and_each_medal_and_reports_its_size():
    font = views._font(12)
    width, height = mascot.size(font)
    assert (width, height) == (90, 108)
    metals = ((4, 4, 4), (5, 5, 5), (6, 6, 6))

    def colors(mood, medals):
        img = Image.new("RGB", (width, height), (0, 0, 0))
        mascot.draw(img, 0, 0, mood, medals, font, (1, 1, 1), (2, 2, 2), metals)
        return {c for _, c in img.getcolors()}

    assert colors("idle", (0, 0, 0)) == {(0, 0, 0), (1, 1, 1), (2, 2, 2)}

    def row_colors(mood, row):
        img = Image.new("RGB", (width, height), (0, 0, 0))
        mascot.draw(img, 0, 0, mood, (0, 0, 0), font, (1, 1, 1), (2, 2, 2), metals)
        band = img.crop((0, row * height // 3, width, (row + 1) * height // 3))
        return {c for _, c in band.getcolors()} - {(0, 0, 0)}

    assert row_colors("idle", 0) == {(2, 2, 2)}               # cap and tail
    assert row_colors("search", 0) == {(1, 1, 1), (2, 2, 2)}  # the sign keeps the face color
    assert row_colors("idle", 1) == {(1, 1, 1)}               # face
    assert row_colors("idle", 2) == {(2, 2, 2)}               # body in the brown of the cap
    assert colors("idle", (1, 0, 0)) == {(0, 0, 0), (1, 1, 1), (2, 2, 2), (4, 4, 4)}
    assert colors("idle", (3, 2, 1)) == {(0, 0, 0), (1, 1, 1), (2, 2, 2), (4, 4, 4), (5, 5, 5), (6, 6, 6)}
