"""The scout on the Status overview: a fur cap with a tail, a face, medals on the chest.

Three rows of text, drawn three times as big. The eyes and the last character of the cap
row (the tail, or a mark in its place) change with what the logger does. The medals are
earned: one place each for Wi-Fi, Bluetooth and the rest, bronze, silver, then gold.
"""

from __future__ import annotations

import random

from PIL import Image, ImageDraw

SCALE = 3
COLS = 5
MEDAL = "^"
# what counts for each place on the chest, and how many of them make bronze, silver, gold
MEDAL_KINDS = (("WIFI",), ("BLE", "BT"), ("AIRCRAFT", "MESH_NODE"))
MEDAL_AT = (100, 1000, 10000)
# mood: the character after the cap, the eyes
MOODS = {
    "idle": ("~", "o o"),
    "search": ("?", "O O"),
    "found": ("!", "^ ^"),
    "sleep": ("z", "- -"),
    "error": ("%", "> <"),
    "blink": ("~", "- -"),
    # a glance widens one eye; both eyes moved to one side looked cross-eyed
    "left": ("~", "O o"),
    "right": ("~", "o O"),
    "search-left": ("?", "O o"),
    "search-right": ("?", "o O"),
    "search-blink": ("?", "- -"),
}


CALM = ("blink", "blink", "double", "glance", "glance", "glance", "both")
BUSY = ("blink", "glance", "glance", "glance", "both", "both")


def _script(ahead: str, left: str, right: str, blink: str, hold: tuple[int, int], moves: tuple[str, ...],
            seed: int) -> list[str]:
    """About a minute of looking around, one entry per frame: mostly ahead for a while, then a blink,
    a double blink, or a glance to one side or to both, often with a blink on the way there or back.
    The seed fixes it, so it is the same on every start and the tests can read it."""
    rng = random.Random(seed)
    frames: list[str] = []
    while len(frames) < 100:
        frames += [ahead] * rng.randint(*hold)
        move = rng.choice(moves)
        if move == "blink":
            frames += [blink]
        elif move == "double":
            frames += [blink, ahead, blink]
        else:
            first, second = rng.sample([left, right], 2)
            if rng.random() < 0.5:
                frames += [blink]
            frames += [first] * rng.randint(2, 4)
            if move == "both":
                frames += [blink] if rng.random() < 0.6 else [ahead]
                frames += [second] * rng.randint(2, 3)
            if rng.random() < 0.4:
                frames += [blink]
    return frames


# what the face does frame by frame, so it is not a still picture; without a fix it is busier
GLANCES = {
    "idle": _script("idle", "left", "right", "blink", (4, 9), CALM, 1),
    "search": _script("search", "search-left", "search-right", "search-blink", (2, 4), BUSY, 2),
}
# what it says, one line each; the app rotates through them
LINES = {
    "off": ["always prepared.", "pick a trail. i am ready.", "scout. packet sniffer."],
    "search": ["0 sats. tried going outside?", "the sky owes me 4 satellites.", "no fix. moss says north."],
    "found": ["new MACs for the collection.", "fresh beacons. delicious.", "that one is new. noted."],
    "trail": ["on the trail.", "sniffing. do not disturb.", "$ tail -f /dev/air"],
    "sleep": ["same networks. i know them.", "zzz. wake me at a new SSID.", "nothing new. counting sheep."],
    "error": ["not my fault().", "something broke. not me.", "error. i blame the weather."],
}
HAPPY_S = 5.0     # this long after something new was found
SLEEPY_S = 120.0  # nothing new for this long


def mood(status: dict, quiet_s: float | None, beat: int | None = None, tick: int = 0) -> tuple[str, str]:
    """The mood and what the scout says. quiet_s: seconds since something new was found, None if
    nothing yet. beat counts frames and makes it look around and blink (None: it holds still);
    tick picks the line."""
    sources = status.get("sources") or {}
    if status.get("alert") or any(s.get("state") == "error" for s in sources.values()):
        face, says = "error", "error"
    elif not status.get("running"):
        face, says = "idle", "off"
    elif ("wifi" in sources or "ble" in sources) and not status.get("fix"):
        face, says = "search", "search"
    elif quiet_s is not None and quiet_s < HAPPY_S:
        face, says = "found", "found"
    elif quiet_s is not None and quiet_s > SLEEPY_S:
        face, says = "sleep", "sleep"
    else:
        face, says = "idle", "trail"
    if beat is not None and face in GLANCES:
        face = GLANCES[face][beat % len(GLANCES[face])]
    return face, LINES[says][tick % len(LINES[says])]


def medals(totals: dict | None) -> tuple[int, int, int]:
    """For each place on the chest: 0 none yet, 1 bronze, 2 silver, 3 gold. totals: all-time counts by kind."""
    totals = totals or {}
    return tuple(sum(sum(totals.get(k, 0) for k in kinds) >= at for at in MEDAL_AT) for kinds in MEDAL_KINDS)


def rows(mood: str, medals: tuple[int, ...] = (0, 0, 0)) -> list[str]:
    tail, eyes = MOODS.get(mood, MOODS["idle"])
    return [f" mmm{tail}", f"({eyes})", "(" + "".join(MEDAL if m else " " for m in medals) + ")"]


def size(font) -> tuple[int, int]:
    """Width and height on screen."""
    return int(font.getlength("M")) * COLS * SCALE, font.size * 3 * SCALE


def draw(img: Image.Image, x: int, y: int, mood: str, medals: tuple[int, ...], font, fg, fur, metals) -> None:
    """Paste the scout onto img. fg: face and marks, fur: cap and tail, metals: bronze, silver, gold."""
    cw = int(font.getlength("M"))
    small = Image.new("RGBA", (cw * COLS, font.size * 3), (0, 0, 0, 0))
    d = ImageDraw.Draw(small)
    for r, line in enumerate(rows(mood, medals)):
        for c, ch in enumerate(line):
            fill = fg
            if r == 0 and ch in "m~":
                fill = fur
            elif r == 2 and ch == MEDAL:
                fill = metals[medals[c - 1] - 1]
            d.text((c * cw, r * font.size), ch, font=font, fill=fill)
    big = small.resize((small.width * SCALE, small.height * SCALE), Image.NEAREST)
    img.paste(big, (x, y), big)
