"""Text a model wrote, taken apart the way Markdown means it.

The reading gives plain records. A text is a list of blocks, and the words of a block are runs
that say which marks they carry. Nothing here writes markup. A template writes the page from the
records and escapes every word. A sign that means nothing where it stands stays a sign, so text
that is no Markdown comes back as it was written. A link becomes its words and its address.
"""
from __future__ import annotations

import bisect
import re

DEEP = 3  # quotes inside quotes that are read as quotes. A deeper one stays text
WAIT = 8  # marks that can wait for their end at one time. An older one stays a sign
_FENCE = re.compile(r"([ \t]*)(`{3,}|~{3,})(.*)")
_HEADING = re.compile(r" {0,3}(#{1,6})[ \t]+(\S.*)")
_QUOTE = re.compile(r" {0,3}> ?")
_POINT = re.compile(r"([ \t]*)(?:[-*+]|(\d{1,3})[.)])[ \t]+(\S.*)")  # a bullet or a short number, then the words of the point
_DASHES = re.compile(r":?-+:?")
_BAR = re.compile(r"(?<!\\)\|")
_TICKS = re.compile(r"`+")
_SIGN = re.compile(
    r"\\([!-/:-@\[-`{-~])"  # a sign behind a backslash, which is no mark
    r"|(`+)"  # a row of ticks, which starts code
    r"|(\*+|_+)"  # a row of stars or underscores, which starts or ends bold and italic
    r"|(?<![A-Za-z0-9_\])])!?\[([^\[\]]*)\]\(([^()\s]+)\)")  # a link or a picture, as its words and its address


# blocks ------------------------------------------------------------------------------------
def _fence(line: str) -> tuple[int, str] | None:
    """How far in a fence stands and the signs it is made of, or None for a line that starts no code."""
    found = _FENCE.fullmatch(line)
    return (len(found[1]), found[2]) if found and not (found[2][0] == "`" and "`" in found[3]) else None


def _fenced(lines: list[str], at: int, indent: int, signs: str) -> tuple[dict, int]:
    """The code after a fence, up to a fence of the same kind that is as long. One that never ends holds the rest."""
    body = []
    while at < len(lines):
        line, bare = lines[at], lines[at].strip()
        if len(bare) >= len(signs) and bare == signs[0] * len(bare):
            break
        body.append(line[min(indent, len(line) - len(line.lstrip(" \t"))):])
        at += 1
    return {"kind": "code", "text": "\n".join(body)}, at + 1


def _rule(bare: str) -> bool:
    signs = bare.replace(" ", "").replace("\t", "") if bare[0] in "-*_" else ""
    return len(signs) >= 3 and signs == signs[0] * len(signs)


def _heading(line: str) -> dict | None:
    found = _HEADING.fullmatch(line.rstrip())
    if not found:
        return None
    said = found[2]
    ended = said.rstrip("#")
    if ended != said and (not ended or ended[-1] in " \t"):  # signs that only close the heading
        said = ended.rstrip()
    return {"kind": "heading", "level": len(found[1]), "runs": runs(said)} if said else None


def _listed(lines: list[str], at: int) -> tuple[dict, int]:
    """A list from its first point on. A point that stands further in goes into one list inside the point before it."""
    first = _POINT.fullmatch(lines[at])
    base, ordered = len(first[1]), first[2] is not None
    top = {"kind": "list", "ordered": ordered, "start": int(first[2] or 1), "points": []}
    last, gap = None, False  # the point that a line without a sign of its own goes on with, and an empty line since
    while at < len(lines):
        line, bare = lines[at], lines[at].strip()
        if not bare:
            gap, at = True, at + 1
            continue
        point = _POINT.fullmatch(line)
        if _fence(line) or _rule(bare):
            break
        if point and len(point[1]) > base:
            holder = top["points"][-1]
            holder["inner"] = holder["inner"] or {"kind": "list", "ordered": point[2] is not None, "start": int(point[2] or 1), "points": []}
            last = {"lines": [point[3].rstrip()], "inner": None}
            holder["inner"]["points"].append(last)
        elif point and len(point[1]) == base and (point[2] is not None) == ordered:
            last = {"lines": [point[3].rstrip()], "inner": None}
            top["points"].append(last)
        elif not point and len(line) - len(line.lstrip(" \t")) > base:
            last["lines"] += ["", bare] if gap else [bare]
        else:
            break
        gap, at = False, at + 1
    for holder in [top, *(point["inner"] for point in top["points"] if point["inner"])]:
        holder["points"] = [{"runs": runs("\n".join(point["lines"])), "inner": point["inner"]} for point in holder["points"]]
    return top, at


def _cells(line: str) -> list[str]:
    """What stands between the bars of one line of a table. A bar behind a backslash is a letter of its cell."""
    bare = line.strip()
    bare = bare[1:] if bare.startswith("|") else bare
    bare = bare[:-1] if bare.endswith("|") and not bare.endswith("\\|") else bare
    return [cell.strip().replace("\\|", "|") for cell in _BAR.split(bare)]


def _columns(line: str) -> int:
    """How many columns the line under a table's head sets with its dashes. 0 for any other line."""
    if "|" not in line or "-" not in line or line.strip(" \t|:-"):
        return 0
    cells = _cells(line)
    return len(cells) if all(_DASHES.fullmatch(cell) for cell in cells) else 0


def blocks(text: str, deep: int = 0) -> list[dict]:
    """A text as its blocks, which are paragraphs, headings, code, lists, quotes, tables and rules."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    found, paragraph, at = [], [], 0

    def close() -> None:
        if paragraph:
            found.append({"kind": "text", "runs": runs("\n".join(paragraph))})
            paragraph.clear()

    while at < len(lines):
        line, bare = lines[at], lines[at].strip()
        if not bare:
            close()
            at += 1
        elif fence := _fence(line):
            close()
            block, at = _fenced(lines, at + 1, *fence)
            found.append(block)
        elif _rule(bare):
            close()
            found.append({"kind": "rule"})
            at += 1
        elif heading := _heading(line):
            close()
            found.append(heading)
            at += 1
        elif deep < DEEP and _QUOTE.match(line):
            close()
            inner = []
            while at < len(lines) and (sign := _QUOTE.match(lines[at])):
                inner.append(lines[at][sign.end():])
                at += 1
            found.append({"kind": "quote", "blocks": blocks("\n".join(inner), deep + 1)})
        elif _POINT.fullmatch(line):
            close()
            block, at = _listed(lines, at)
            found.append(block)
        elif "|" in line and at + 1 < len(lines) and (wide := _columns(lines[at + 1])) and len(head := _cells(line)) == wide:
            close()
            rows, at = [], at + 2
            while at < len(lines) and "|" in lines[at]:
                cells = [runs(cell) for cell in _cells(lines[at])]
                rows.append(cells + [[] for _ in range(wide - len(cells))])
                at += 1
            found.append({"kind": "table", "head": [runs(cell) for cell in head], "rows": rows})
        else:
            paragraph.append(line.rstrip())
            at += 1
    close()
    return found


# runs --------------------------------------------------------------------------------------
def _in_word(letter: str) -> bool:
    return letter.isascii() and letter.isalnum()


def runs(text: str) -> list[dict]:
    """The words of a block as runs. Each run says which of bold, italic and code it carries."""
    parts, waiting, ticks, at = [], [], None, 0  # each part is what it is and what it holds
    while (found := _SIGN.search(text, at)) is not None:
        start = found.start()
        if start > at:
            parts.append(["text", text[at:start]])
        at = found.end()
        if found[1] is not None:
            parts.append(["text", found[1]])
        elif found[2] is not None:
            if ticks is None:  # where each row of ticks starts, by its length, since code ends at a row as long as its first
                ticks = {}
                for row in _TICKS.finditer(text):
                    ticks.setdefault(len(row[0]), []).append(row.start())
            same = ticks.get(len(found[2]), [])  # a row that starts behind a backslash is shorter than any that was counted
            end = bisect.bisect_right(same, start)
            if end == len(same):
                parts.append(["text", found[2]])
                continue
            code = text[at:same[end]].replace("\n", " ")
            parts.append(["code", code[1:-1] if code[:1] == code[-1:] == " " and code.strip(" ") else code])
            at = same[end] + len(found[2])
        elif found[3] is not None:
            row, before, after = found[3], text[start - 1:start], text[at:at + 1]
            # A row opens in front of a word and closes behind one. Inside a word or a number it is a sign, as in 2*3 and a_b.
            closes = len(row) <= 3 and before.strip() and not _in_word(after)
            opens = len(row) <= 3 and after.strip() and not _in_word(before)
            match = next((place for place in range(len(waiting) - 1, -1, -1) if parts[waiting[place]][1] == row), None) if closes else None
            if match is not None:
                parts[waiting[match]][0] = "open"
                del waiting[match:]
            elif opens:
                waiting.append(len(parts))
                del waiting[:-WAIT]
            parts.append(["shut" if match is not None else "text", row])
        else:
            inner = runs(found[4])
            said = "".join(run["text"] for run in inner)
            parts += [["runs", inner], ["text", f" ({found[5]})"]] if said.strip() and said != found[5] else [["text", found[5]]]
    parts.append(["text", text[at:]])
    out, bold, italic = [], 0, 0

    def add(piece: str, *marks: bool) -> None:
        if piece and out and out[-1][1] == marks:
            out[-1][0].append(piece)
        elif piece:
            out.append(([piece], marks))

    for kind, held in parts:
        if kind in ("open", "shut"):
            turn = 1 if kind == "open" else -1
            bold, italic = bold + turn * (len(held) != 1), italic + turn * (len(held) != 2)
        elif kind == "runs":
            for run in held:
                add(run["text"], bold > 0 or run["bold"], italic > 0 or run["italic"], run["code"])
        else:
            add(held, bold > 0, italic > 0, kind == "code")
    return [{"text": "".join(pieces), "bold": marks[0], "italic": marks[1], "code": marks[2]} for pieces, marks in out]
