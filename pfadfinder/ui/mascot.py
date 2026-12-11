"""The fox on the Status overview: an abstract face whose eyes follow what the logger does.

The face is drawn from its left half (mirrored) and one eye per mood, so it stays symmetric.
"""

from __future__ import annotations

from PIL import ImageDraw

SCALE = 3
# left half, 12 columns: # fur, + inner ear and cheek, o cut out, . nothing
FACE = [
    ".#..........",
    ".##.........",
    ".#+#........",
    ".#++#.......",
    ".#++########",
    ".###########",
    "############",
    "############",
    "############",
    ".###########",
    "..++########",
    "...+++######",
    ".....+++####",
    ".......++##o",
    ".........##o",
    "..........##",
]
EYE_AT = (5, 6)  # column and row of the left eye in the left half
EYES = {
    "idle": ["#oo#", "#oo#", "#oo#"],
    "happy": ["#oo#", "o##o", "####"],
    "search": ["#oo#", "oooo", "#oo#"],
    "sleepy": ["####", "oooo", "####"],
    "error": ["o##o", "#oo#", "o##o"],
}
WIDTH, HEIGHT = 2 * len(FACE[0]) * SCALE, len(FACE) * SCALE
HAPPY_S = 5.0     # this long after something new was found
SLEEPY_S = 120.0  # nothing new for this long


def mood(status: dict, quiet_s: float | None, blink: bool = False) -> tuple[str, str]:
    """Eyes and what the fox says. quiet_s: seconds since something new was found, None if nothing yet.
    blink closes open eyes for one frame."""
    sources = status.get("sources") or {}
    if status.get("alert") or any(s.get("state") == "error" for s in sources.values()):
        return "error", "Something is wrong."
    if not status.get("running"):
        eyes, says = "idle", "Ready when you are."
    elif ("wifi" in sources or "ble" in sources) and not status.get("fix"):
        return "search", "Sniffing for satellites..."
    elif quiet_s is not None and quiet_s < HAPPY_S:
        return "happy", "Found new ones!"
    elif quiet_s is not None and quiet_s > SLEEPY_S:
        return "sleepy", "Nothing new here. Zzz"
    else:
        eyes, says = "idle", "On the trail."
    return ("sleepy" if blink else eyes), says


def pixels(mood: str) -> list[str]:
    """The whole face as rows of # + o and dots."""
    half = [list(row) for row in FACE]
    x0, y0 = EYE_AT
    for dy, row in enumerate(EYES.get(mood, EYES["idle"])):
        half[y0 + dy][x0:x0 + len(row)] = row
    return ["".join(row) + "".join(reversed(row)) for row in half]


def draw(d: ImageDraw.ImageDraw, x: int, y: int, mood: str, fur, shade, hole) -> None:
    colors = {"#": fur, "+": shade, "o": hole}
    for row, line in enumerate(pixels(mood)):
        for col, ch in enumerate(line):
            if ch != ".":
                px, py = x + col * SCALE, y + row * SCALE
                d.rectangle((px, py, px + SCALE - 1, py + SCALE - 1), fill=colors[ch])
