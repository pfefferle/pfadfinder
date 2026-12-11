from PIL import Image, ImageDraw

from pfadfinder.ui import mascot, views
from tests.ui.fixtures import STATUS_DRIVE

IDLE = {**STATUS_DRIVE, "mode": None, "running": False, "sources": {}, "counts": {}, "fix": None}


def test_every_mood_is_a_symmetric_face_of_the_same_size():
    faces = {m: mascot.pixels(m) for m in mascot.EYES}
    for rows in faces.values():
        assert len(rows) * mascot.SCALE == mascot.HEIGHT
        assert all(len(r) * mascot.SCALE == mascot.WIDTH and r == r[::-1] for r in rows)
    assert len({tuple(rows) for rows in faces.values()}) == len(mascot.EYES)  # each mood looks different


def test_mood_follows_the_logger():
    assert mascot.mood(IDLE, None)[0] == "idle"
    assert mascot.mood({**STATUS_DRIVE, "fix": None}, None)[0] == "search"
    assert mascot.mood(STATUS_DRIVE, 2)[0] == "happy"
    assert mascot.mood(STATUS_DRIVE, 30) == ("idle", "On the trail.")
    assert mascot.mood(STATUS_DRIVE, None)[0] == "idle"  # nothing new seen yet: not asleep
    assert mascot.mood(STATUS_DRIVE, 121)[0] == "sleepy"


def test_mood_error_wins():
    assert mascot.mood({**STATUS_DRIVE, "alert": "gps: gpsd connection lost"}, 2)[0] == "error"
    broken = {**STATUS_DRIVE, "sources": {"wifi": {"device": "wlan0", "state": "error", "error": "gone"}}}
    assert mascot.mood(broken, 2)[0] == "error"
    assert mascot.mood({**IDLE, "alert": "config: not loaded"}, None)[0] == "error"


def test_sky_and_mesh_do_not_wait_for_a_fix():
    sky = {**STATUS_DRIVE, "mode": "sky", "fix": None, "sources": {"adsb": {"state": "running"}}}
    assert mascot.mood(sky, 30)[0] == "idle"


def test_blinks_only_with_open_eyes():
    assert mascot.mood(STATUS_DRIVE, 30, blink=True) == ("sleepy", "On the trail.")
    assert mascot.mood(IDLE, None, blink=True) == ("sleepy", "Ready when you are.")
    assert mascot.mood(STATUS_DRIVE, 2, blink=True)[0] == "happy"
    assert mascot.mood({**STATUS_DRIVE, "fix": None}, None, blink=True)[0] == "search"


def test_captions_fit_next_to_the_face():
    font = views.font_for(7)
    room = views.W - views.MASCOT_X - mascot.WIDTH - 10 - 4
    cases = [(IDLE, None), ({**STATUS_DRIVE, "fix": None}, None), (STATUS_DRIVE, 2), (STATUS_DRIVE, 30),
             (STATUS_DRIVE, 500), ({**STATUS_DRIVE, "alert": "x"}, 2)]
    captions = {mascot.mood(st, quiet)[1] for st, quiet in cases}
    assert len(captions) == len(cases)
    for text in captions:
        assert font.getlength(text) <= room, text


def test_draw_uses_the_three_colors():
    img = Image.new("RGB", (mascot.WIDTH, mascot.HEIGHT), (0, 0, 0))
    mascot.draw(ImageDraw.Draw(img), 0, 0, "idle", (1, 1, 1), (2, 2, 2), (3, 3, 3))
    assert {c for _, c in img.getcolors()} == {(0, 0, 0), (1, 1, 1), (2, 2, 2), (3, 3, 3)}
