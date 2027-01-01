"""How one sample looks. A card shows how it begins, so a person can pick it. A picture shows its shape
and none of its words, the way a photo from far away shows a page of a book.

A picture is made of plain bars. Each line of a text or of code becomes a row, and each word a bar as
long as the word. So code looks like code and a list like a list, and nobody can read it.
"""
from __future__ import annotations

import dataclasses
import json
import re

from oiv.redact import redact
from oiv.samples import AFTER_EDIT, AFTER_ERROR, CODE, LONG, NAMES, SHORT, THINKING, Sample, failed
from oiv.sessions.opencode import CHANGES, RUNS, Part
from oiv.studio import transcript, words

WIDE, HIGH, EDGE = 160, 100, 12  # the room of a picture, and what stays free at its sides
ROWS = 9  # lines a card shows
LETTERS = 96  # letters of a line on a card
BAND = 11  # what the sign of an edit or an error takes at the top of a picture
_KEYS = frozenset("and as async await break case catch class const continue def del do elif else enum except export extends final finally fn for from function if impl import "
                  "in interface is let match mod new not or package pass private public pub raise return self static struct super switch this throw try type use var void "
                  "while with yield".split())
_WORD = re.compile(r"(?P<note>#.*|//.*)|(?P<text>\"[^\"]*\"?|'[^']*'?|`[^`]*`?)|(?P<word>\w+)|(?P<sign>[^\w\s]+)")
_MARKS = re.compile(r"[*_`]{1,3}|^#{1,6}\s+|^>\s?")


def _given(part: Part) -> dict:
    try:
        held = json.loads(part.input) if part.input else {}
    except (ValueError, RecursionError):
        return {}
    return held if isinstance(held, dict) else {}


def _masked(part: Part) -> Part:
    """A part with its secrets masked. Each text is masked as a whole, since a key can take more than one line."""
    given = _given(part)
    return dataclasses.replace(part, text=words.shown(part.text), output=words.shown(part.output), error=words.shown(part.error),
                               input=json.dumps(redact(given), ensure_ascii=False) if given else words.shown(part.input))


def _text(given: dict, *names: str) -> str:
    return next((given[name] for name in names if isinstance(given.get(name), str)), "")


# what a sample is made of ------------------------------------------------------------------------------
def _rows(sample: Sample) -> tuple[str, list[tuple[str, str]]]:
    """How a sample is drawn, and its lines, each with the tone it wears."""
    part, given = sample.part, _given(sample.part)
    if sample.kind == THINKING:
        return "notes", [("note", line) for line in part.text.splitlines() if line.strip()]
    if part.kind != "tool":
        if sample.kind == CODE:
            return "code", [("code", line) for line in part.text.splitlines() if not line.lstrip().startswith(("```", "~~~"))]
        return "page" if sample.kind == LONG else "line", [("page", line) for line in part.text.splitlines() if line.strip()]
    if part.name in CHANGES:
        old, new, whole = _text(given, "oldString"), _text(given, "newString"), _text(given, "content", "patch", "patchText")
        if old or new:
            return "diff", [(line["way"], line["text"]) for block in transcript._changed(old, new) for line in block["lines"]]
        if whole:
            return "code", [("code", line) for line in whole.splitlines()]
    back = transcript._plain(part.output or part.error).splitlines()
    command = _text(given, "command", "code") if part.name in RUNS else ""
    if sample.kind == CODE and command:
        return "code", [("code", line) for line in command.splitlines()]
    first = command.splitlines() or [" ".join(filter(None, (part.name, *(value if isinstance(value, str) else json.dumps(value) for value in given.values()))))]
    return "terminal", [*(("order", line) for line in first), *(("trouble" if failed(part) else "back", line) for line in back if line.strip())]


def _size(sample: Sample, scene: str, rows: list) -> str:
    """How much of it there is, in few words."""
    if scene in ("page", "line", "notes"):
        return words.plural(len(sample.part.text.split()), "word")
    if scene == "terminal":
        return ""
    return words.plural(len(rows), "line")


# the picture ----------------------------------------------------------------------------------------------
class _Sheet:
    """Bars on a small sheet, one path for each tone."""

    def __init__(self, top: float):
        self.top, self.paths = top, {}

    def bar(self, tone: str, x: float, y: float, width: float, height: float) -> float:
        """Draws a bar as far as the sheet goes and returns where it ended."""
        width = min(width, WIDE - EDGE - x)
        if width > 0.5 and y + height <= HIGH - 2:
            self.paths[tone] = self.paths.get(tone, "") + f"M{x:g} {y:g}h{width:g}v{height:g}h-{width:g}z"
        return x + max(0.0, width)

    def dot(self, tone: str, x: float, y: float, size: float) -> None:
        if x + size <= WIDE - EDGE and y + size <= HIGH - 2:
            half = size / 2
            self.paths[tone] = self.paths.get(tone, "") + f"M{x:g} {y + half:g}a{half:g} {half:g} 0 1 0 {size:g} 0a{half:g} {half:g} 0 1 0 -{size:g} 0z"


def _round(value: float) -> float:
    return round(value, 1)


def _code_row(sheet: _Sheet, line: str, y: float, tone: str = "") -> None:
    line = line.expandtabs(4)
    x = EDGE + min(60.0, (len(line) - len(line.lstrip())) * 2.0)
    for found in _WORD.finditer(line.strip()[:120]):
        kind, said = found.lastgroup, found.group()
        mine = tone or ("key" if kind == "word" and said in _KEYS else {"word": "plain", "sign": "sign"}.get(kind, kind))
        x = _round(sheet.bar(mine, _round(x), y, _round(len(said) * 1.7), 3.4) + 1.6)


def _prose_rows(sheet: _Sheet, rows: list[str], y: float, tall: float, wide: float, gap: float, tone: str) -> None:
    """Words as bars that wrap like the lines of a page. A heading is thick and a point of a list has its dot."""
    for row in rows:
        head, point = bool(re.match(r"#{1,6}\s", row)), re.match(r"\s*(?:[-*+]|\d+[.)])\s+", row)
        x = start = EDGE + (9 if point else 0)
        if point:
            sheet.dot(tone, EDGE + 1, _round(y + tall / 2 - 1.5), 3)
            row = row[point.end():]
        for word in _MARKS.sub("", row).split()[:160]:
            width = min(_round(len(word) * wide), WIDE - 2 * EDGE - 9)
            if x > start and x + width > WIDE - EDGE:
                x, y = start, _round(y + gap)
            if y > HIGH:
                return
            x = _round(sheet.bar("strong" if head else tone, x, y, width, tall) + wide * 1.5)
        y = _round(y + gap * 1.45)


def _picture(sample: Sample, scene: str, rows: list[tuple[str, str]]) -> dict:
    top = (BAND if sample.after else 0) + 11
    sheet = _Sheet(top)
    if scene in ("page", "line"):
        big = scene == "line"
        _prose_rows(sheet, [line for _, line in rows], top + (8 if big else 0), 6 if big else 3.2, 3.4 if big else 1.9, 14 if big else 7, "page")
    elif scene == "notes":
        x, y = EDGE, top
        for word in " ".join(line for _, line in rows).split()[:400]:
            size = 2.4 + min(len(word), 10) * 0.28
            if x + size > WIDE - EDGE:
                x, y = EDGE, _round(y + 8.6)
            if y > HIGH:
                break
            sheet.dot("note", x, _round(y + (5.2 - size) / 2), _round(size))
            x = _round(x + size + 2.6)
    else:
        for at, (tone, line) in enumerate(rows[:14]):
            y = _round(top + at * 6.4)
            if scene == "terminal":
                x = EDGE
                if tone == "order" and at == 0:
                    x = sheet.bar("prompt", x, y, 3.4, 3.4) + 3
                for word in line.split()[:40]:
                    x = _round(sheet.bar(tone, _round(x), y, _round(len(word) * 1.7), 3.4) + 2)
            else:
                if tone in ("in", "out"):
                    sheet.bar(f"{tone}side", 4, _round(y - 1.2), 2.4, 5.8)
                _code_row(sheet, line, y, tone if tone in ("in", "out") else "same" if tone == "same" else "")
    return {"scene": scene, "band": sample.after, "paths": list(sheet.paths.items())}


# the card ---------------------------------------------------------------------------------------------------
def _named(sample: Sample, scene: str) -> tuple[str, str, str]:
    """The sign of a sample, what it is called, and what it was about."""
    if sample.kind == THINKING:
        line = transcript._thought(sample.part)
        return "thought", line["did"], ""
    if sample.part.kind != "tool":
        return {CODE: "code", LONG: "page", SHORT: "line"}[sample.kind], NAMES[sample.kind], ""
    line = transcript._tool(sample.part)
    script = sample.kind == CODE and sample.part.name in RUNS
    return "code" if script else line["icon"], "Ran a script" if script else line["did"], "" if script or line["icon"] == "terminal" else line["what"].rsplit("/", 1)[-1] if line["tail"] else line["what"]


def tile(sample: Sample) -> dict:
    """Everything a card says about a sample. What comes from the session has its secrets masked and is cut short."""
    sample = dataclasses.replace(sample, part=_masked(sample.part))
    scene, rows = _rows(sample)
    icon, name, about = _named(sample, scene)
    lines = []
    for tone, line in rows[:ROWS]:
        prose = scene in ("page", "line", "notes")
        lines.append({"tone": tone, "text": words.excerpt(_MARKS.sub("", line), LETTERS * 4) if prose else line.expandtabs(4).rstrip()[:LETTERS]})
    return {"id": sample.id, "kind": sample.kind, "fits": " ".join(sample.fits), "after": {"edit": NAMES[AFTER_EDIT], "error": NAMES[AFTER_ERROR]}.get(sample.after, ""),
            "model": sample.model, "provider": sample.provider, "icon": icon, "name": name, "about": about, "scene": scene, "lines": lines,
            "size": _size(sample, scene, rows), "picture": _picture(sample, scene, rows)}
