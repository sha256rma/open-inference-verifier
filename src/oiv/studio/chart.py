"""The scale as a picture. Where the pointer went, answer by answer, between its two lines.

A template draws it as an SVG from the numbers made here, so a page needs no script to show
it. Up on the page is toward "matches".
"""
from __future__ import annotations

import math

from oiv.studio.words import far, plural, points

WIDTH, HEIGHT = 320, 176
WIDE = (640, 232)  # the size on a report's own page, where there is room
LEFT, RIGHT, TOP, BOTTOM = 8, 48, 8, 26  # room around the plot. The pointer's number stands to the right and the count under it
PLACE_WIDTH, PLACE_ROOM = 340, 7  # the strip that shows how usual one response is, and the room at its ends for the mark on it
OVER = 1.35  # the picture reaches this many times as far as a line, since the pointer can come to rest beyond one
LEAST = 10  # answers the picture is wide for at least, so a reading of a few does not fill it with one step


def _short(number: float) -> str:
    return f"{number:.1f}".rstrip("0").rstrip(".")


def _signed(line: float) -> tuple[str, str]:
    return f"+{far(line)}", f"\u2212{far(line)}"


def scale(part: dict | None, width: int = WIDTH, height: int = HEIGHT, unit: str = "points") -> dict | None:
    """What a template draws for one reading of the scale. None for a finding that is no reading. `unit` is what the reader knows the pointer by."""
    detail = (part or {}).get("detail")
    trail = detail.get("trail") if isinstance(detail, dict) else None
    if not part or part.get("method") not in ("text-audit", "program") or not isinstance(trail, list):
        return None
    line = part.get("mark")
    line = float(line) if isinstance(line, (int, float)) and not isinstance(line, bool) and line > 0 else 20.0
    way = []
    for position in trail:  # a file somebody changed by hand can hold anything, and it is drawn as far as it holds numbers
        if not isinstance(position, (int, float)) or isinstance(position, bool) or not math.isfinite(position):
            break
        way.append(float(position))
    right, bottom, reach = width - RIGHT, height - BOTTOM, line * OVER
    step = (right - LEFT) / max(len(way), LEAST)
    across = lambda count: round(LEFT + count * step, 1)
    down = lambda position: round(TOP + (reach - min(reach, max(-reach, position))) / (2 * reach) * (bottom - TOP), 1)
    zero, upper, lower = down(0.0), down(line), down(-line)
    plus, minus = _signed(line)
    view = {
        "width": width, "height": height, "left": LEFT, "right": right, "top": TOP, "bottom": bottom, "zero": zero, "upper": upper, "lower": lower,
        "step": round(step, 2), "line": line, "reach": round(reach, 2), "names": {"upper": f"Matches {plus}", "lower": f"Differs {minus}"},
        "trail": [round(position, 2) for position in way], "path": "", "area": "", "dot": None, "label": None,
        "count": {"x": across(len(way)) if way else LEFT, "y": height - 8, "text": plural(len(way), "response"), "anchor": "start"},
        "said": f"OIV has read no response yet. The lines stand at {plus} and {minus} {unit}.",
    }
    if not way:
        return view
    spots = [(LEFT, zero), *((across(count), down(position)) for count, position in enumerate(way, start=1))]
    path = "M" + " L".join(f"{_short(x)},{_short(y)}" for x, y in spots)
    x, y = spots[-1]
    view.update(
        path=path, area=f"{path} L{_short(x)},{_short(zero)} Z",
        dot={"x": x, "y": y, "side": "up" if way[-1] > 0 else "down" if way[-1] < 0 else "none"},
        label={"x": x + 9, "y": min(bottom, max(TOP + 9.0, y + 4.0)), "text": points(way[-1])},
        said=f"The pointer stands at {points(way[-1])} {unit} after {plural(len(way), 'response')}. The lines stand at {plus} and {minus} {unit}.")
    view["count"]["anchor"] = "end" if x > (LEFT + right) / 2 else "start"
    return view


def spot(view: dict, count: int) -> dict:
    """Where the pointer stood after one of the responses, as a mark on the picture. It says which way that response moved it."""
    trail, reach = [0.0, *view["trail"]], view["reach"]
    height = (reach - min(reach, max(-reach, trail[count]))) / (2 * reach)
    step = (view["right"] - view["left"]) / max(len(view["trail"]), LEAST)
    return {"x": round(view["left"] + count * step, 1), "y": round(view["top"] + height * (view["bottom"] - view["top"]), 1),
            "side": "up" if trail[count] > trail[count - 1] else "down" if trail[count] < trail[count - 1] else "none"}


def place(low: float, high: float, at: float, even: float) -> dict:
    """One response among the reference's, from the least usual on the left to the most usual on the right. Responses as usual
    as this one share the stretch between `low` and `high`, which is drawn where the mark does not cover it. Under `even` a
    response moves the pointer down."""
    across = lambda share: round(PLACE_ROOM + share * (PLACE_WIDTH - 2 * PLACE_ROOM), 1)
    equals = round(across(high) - across(low), 1)
    return {"width": PLACE_WIDTH, "left": across(0), "even": across(even), "right": across(1), "from": across(low), "equals": equals if equals > 2 * PLACE_ROOM else 0,
            "at": across(at), "side": "down" if at < even else "up",
            "said": f"It ranks at {at:.0%}, from the least usual at 0% to the most usual at 100%."}
