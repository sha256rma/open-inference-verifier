"""What a model did for one message, told the way a person would write it down.

Each thing it did is one line, with more under it for whoever opens the line. Nothing here writes
markup. A line and what stands under it are plain records, and the template writes them out.
Whatever comes from a session has its secrets masked before it goes into a record.
"""
from __future__ import annotations

import difflib
import json
import math
import re

from oiv.redact import redact
from oiv.sessions import opencode
from oiv.studio import prose, words

LINE = 150  # letters of a command, a name or a first thought on its line
WHOLE = 1000  # letters of a path, an address or a pattern on its line, which shows them all once it is opened
FITS = 60  # letters of an input that fit on its row. A longer one gets a block
TOLD = 4000  # letters of one text that are shown
MATCHED = 300  # lines of an edit that are compared one by one. A longer edit shows all that went out, then all that came in
WAITING = ("pending", "streaming", "running")  # what OpenCode calls a tool until it is done
STATES = {"completed": "Done", "in_progress": "In progress", "cancelled": "Dropped"}  # of a to-do. Any other one is open
# What a terminal takes as an order and never shows, such as a color, a move of the cursor or a title for its window.
_ORDERS = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b\n]*(?:\x07|\x1b\\)?|[@-Z\\^_])")
_UNSEEN = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


# what goes into a record -------------------------------------------------------------------
def _plain(text: str) -> str:
    """What a tool printed, without the orders it gave to a terminal."""
    return _UNSEEN.sub("", _ORDERS.sub("", text).replace("\r\n", "\n").replace("\r", "\n"))


def _given(written: str) -> tuple[dict, str]:
    """What a tool was given, by name, with its secrets masked. Input that has no names comes back as text, masked too."""
    try:
        held = json.loads(written) if written else {}
    except (ValueError, RecursionError):  # the model was still writing it, or it never was JSON
        return {}, words.shown(written)
    if isinstance(held, dict):
        return redact(held), ""
    return {}, words.shown(json.dumps(redact(held), ensure_ascii=False, indent=2))


def _said(held: dict, *names: str) -> str:
    """The first of these names that holds text. Nothing where each is missing or holds something else."""
    return next((words.shown(held[name]) for name in names if isinstance(held.get(name), str) and held[name].strip()), "")


def _number(held: dict, name: str) -> int | None:
    """A whole number under a name. None for anything else, and for a number too long for a line."""
    value = held.get(name)
    return value if isinstance(value, int) and not isinstance(value, bool) and abs(value) < 10 ** 9 else None


def _capped(text: str, of: str = "") -> tuple[str, str]:
    """A text as far as it is shown, and a sentence that says how much of it that is."""
    if len(text) <= TOLD:
        return text, ""
    return text[:TOLD], f"Shows the first {words.number(TOLD)} of {words.number(len(text))} letters{of}."


def _block(kind: str, text: str) -> list[dict]:
    """One text under a line, or nothing where there is no text."""
    shown, cut = _capped(text)
    return [{"kind": kind, "text": shown, "cut": cut}] if text else []


def _rows(given: dict) -> list[dict]:
    """Each input on a row of its own, by its name. A value that holds others is written as indented JSON."""
    rows = []
    for name, value in given.items():
        if isinstance(value, (dict, list)):
            said = json.dumps(value, ensure_ascii=False, indent=2)
        elif isinstance(value, bool) or value is None:
            said = {True: "yes", False: "no", None: ""}[value]
        else:
            said = value if isinstance(value, str) else json.dumps(value)
        text, cut = _capped(words.shown(said))
        rows.append({"name": words.excerpt(words.shown(name), LINE), "text": text, "cut": cut,
                     "long": isinstance(value, (dict, list)) or len(text) > FITS or "\n" in text})
    return [{"kind": "rows", "rows": rows}] if rows else []


def _place(given: dict) -> str:
    """A file's place, the short way. One that is too long keeps its end, where the name of the file stands."""
    path = words.short_path(_said(given, "path", "filePath"))
    return path if len(path) <= WHOLE else "\u2026" + path[1 - WHOLE:]


def _changed(old: str, new: str) -> list[dict]:
    """The lines an edit took out and the lines it put in, in the order a reader meets them."""
    (old, less), (new, fewer) = _capped(old, " that went out"), _capped(new, " that came in")
    before, after = old.splitlines(), new.splitlines()
    whole = [("replace", 0, len(before), 0, len(after))]
    lines = []
    for step, a, b, c, d in difflib.SequenceMatcher(None, before, after).get_opcodes() if max(len(before), len(after)) <= MATCHED else whole:
        if step == "equal":
            lines += [{"way": "same", "sign": " ", "text": line} for line in before[a:b]]
        else:
            lines += [{"way": "out", "sign": "\u2212", "text": line} for line in before[a:b]]
            lines += [{"way": "in", "sign": "+", "text": line} for line in after[c:d]]
    return [{"kind": "diff", "lines": lines, "cut": " ".join(filter(None, (less, fewer)))}] if lines else []


# a line for each tool ----------------------------------------------------------------------
def _line(icon: str, did: str, what: str = "", more: str = "", detail=(), fact: str = "", whole: bool = True, tail: bool = False) -> dict:
    """One thing the model did. `what` is of the session and goes in mono, `more` is said in quiet ink, and a `fact` is short.

    A line that holds the whole of `what` shows all of it once it is opened. Where the end of it says most, as in a
    path, a line too short for it cuts its start."""
    return {"kind": "did", "icon": icon, "did": did, "what": what, "whole": whole, "tail": tail, "more": more, "fact": fact,
            "bad": "", "note": "", "detail": list(detail)}


def _shell(given: dict, noted: dict) -> dict:
    command, left = _said(given, "command"), _number(noted, "exit")
    line = _line("terminal", "Ran a command", words.excerpt(command.strip().split("\n")[0], LINE), detail=_block("code", command) or _rows(given),
                 whole=False)
    line["bad"] = f"Exit {left}" if left else ""
    return line


def _execute(given: dict, noted: dict) -> dict:
    return _line("terminal", "Ran code", detail=_block("code", _said(given, "code")) or _rows(given))


def _read(given: dict, noted: dict) -> dict:
    path, first = _place(given), _number(given, "offset") or 1
    return _line("report", "Read" if path else "Read a file", path, detail=[] if path else _rows(given),
                 fact=f"from line {words.number(first)}" if first > 1 else "", tail=True)


def _write(given: dict, noted: dict) -> dict:
    path, content = _place(given), given.get("content")
    if not path or not isinstance(content, str):
        return _line("pencil", "Wrote" if path else "Wrote a file", path, detail=_rows(given), tail=True)
    return _line("pencil", "Wrote", path, detail=_block("code", words.shown(content)), tail=True)


def _edit(given: dict, noted: dict) -> dict:
    path, old, new = _place(given), given.get("oldString"), given.get("newString")
    if not path or not isinstance(old, str) or not isinstance(new, str):
        return _line("pencil", "Edited" if path else "Edited a file", path, detail=_rows(given), tail=True)
    return _line("pencil", "Edited", path, detail=_changed(words.shown(old), words.shown(new)), tail=True)


def _fetched(given: dict, noted: dict) -> dict:
    address = words.excerpt(_said(given, "url"), WHOLE)
    return _line("globe", "Fetched" if address else "Fetched a page", address, detail=[] if address else _rows(given))


def _grep(given: dict, noted: dict) -> dict:
    pattern, found = words.excerpt(_said(given, "pattern"), WHOLE), _number(noted, "matches")
    return _line("search", "Searched for" if pattern else "Searched", pattern, detail=[] if pattern else _rows(given),
                 fact="" if found is None else f"{words.number(found)} match{'' if found == 1 else 'es'}")


def _glob(given: dict, noted: dict) -> dict:
    pattern, found = words.excerpt(_said(given, "pattern"), WHOLE), _number(noted, "count")
    return _line("search", "Looked for files", pattern, detail=[] if pattern else _rows(given), fact="" if found is None else words.plural(found, "file"))


def _asked(given: dict, noted: dict) -> dict:
    """The questions a tool put to the reader. OpenCode notes the answers beside them, one list for each question."""
    questions, answers = (held.get(name) if isinstance(held.get(name), list) else [] for held, name in ((given, "questions"), (noted, "answers")))
    asked = []
    for question, answer in zip(questions, answers + [None] * len(questions)):
        answer = ", ".join(one for one in answer if isinstance(one, str)) if isinstance(answer, list) else answer if isinstance(answer, str) else ""
        (text, cut), (answer, more) = _capped(_said(question, "question", "header") if isinstance(question, dict) else ""), _capped(words.shown(answer))
        if text:
            asked.append({"text": text, "answer": answer, "cut": cut or more})
    return _line("question", f"Asked you {words.number(len(asked))} questions" if len(asked) > 1 else "Asked you a question",
                 detail=[{"kind": "asked", "asked": asked}] if asked else _rows(given))


def _todos(given: dict, noted: dict) -> dict:
    """A to-do list as the model left it, each to-do with its state."""
    if given.get("todos") == []:
        return _line("check", "Cleared the to-do list")
    rows = []
    for todo in given["todos"] if isinstance(given.get("todos"), list) else []:
        state, (text, cut) = (todo.get("status"), _capped(_said(todo, "content"))) if isinstance(todo, dict) else ("", ("", ""))
        if text:
            rows.append({"name": STATES.get(state, "Open") if isinstance(state, str) else "Open", "text": text, "cut": cut, "long": False})
    done = sum(row["name"] == "Done" for row in rows)
    return _line("check", "Updated the to-do list", detail=[{"kind": "rows", "rows": rows}] if rows else _rows(given),
                 fact=f"{words.number(done)} of {words.number(len(rows))} done" if rows else "")


def _used(name: str, given: dict) -> dict:
    """A tool the studio has no words for. Its line names it and tells the first thing it was given."""
    first = next((value for value in given.values() if isinstance(value, str) and value.strip()), "")
    return _line("tool", "Used" if name else "Used a tool", name, words.excerpt(words.shown(first), LINE), _rows(given))


# How each tool of OpenCode is told. One with no name here is told with its name and its inputs.
TOOLS = {"shell": _shell, "bash": _shell, "execute": _execute, "read": _read, "write": _write, "edit": _edit, "webfetch": _fetched,
         "question": _asked, "grep": _grep, "glob": _glob, "todowrite": _todos}
SAY_ALL = (_write, _edit, _asked, _todos)  # their lines and what stands under them say all, so what the tool gave back is left out


def _tool(part: opencode.Part) -> dict:
    """One call of a tool as a line. Under it stands what the tool was given and what came back."""
    (given, unnamed), noted, view = _given(part.input), _given(part.metadata)[0], TOOLS.get(part.name)
    line = view(given, noted) if view else _used(words.excerpt(words.shown(part.name), LINE), given)
    line["detail"] = _block("code", unnamed) + line["detail"]
    back = words.shown(_plain(part.output))
    if view not in SAY_ALL:
        line["detail"] += _block("back", back)
        if back and noted.get("truncated") is True:
            line["detail"].append({"kind": "note", "text": "OpenCode cut this output short."})
    if part.status == "error":
        line["bad"] = "Failed"
        line["detail"] += _block("trouble", words.shown(_plain(part.error)))
    elif part.status in WAITING:
        line["note"] = "Running"
    return line


def _thought(part: opencode.Part) -> dict:
    """What the model thought before it answered, folded under the first words of it."""
    blocks, took = prose.blocks(words.shown(part.text)), round(part.seconds or 0)
    first = next(("".join(run["text"] for run in block["runs"]) for block in blocks if "runs" in block), "")
    spent = f"{took} s" if took < 60 else words.duration(took)
    return _line("dots", f"Thought for {spent}" if took else "Thinking", more=words.excerpt(first, LINE), detail=[{"kind": "prose", "blocks": blocks}])


# the flow ----------------------------------------------------------------------------------
def flow(steps: list[opencode.Step]) -> list[dict]:
    """Everything a model did for one message, in the order it happened. A call that failed says why at its place."""
    found = []
    for step in steps:
        for part in step.parts:
            found.append(_tool(part) if part.kind == "tool" else _thought(part) if part.kind == "reasoning" else
                         {"kind": "text", "blocks": prose.blocks(words.shown(part.text))})
        if step.error:
            found.append({"kind": "trouble", "text": words.shown(step.error)})
    return found


def totals(steps: list[opencode.Step]) -> str:
    """The calls a message took, with their tokens, their cost and their time added up. Nothing for a message without a call."""
    if not steps:
        return ""
    tokens, out = (sum(sum(getattr(step, name) for name in names) for step in steps)
                   for names in (("input", "cache_read", "cache_write"), ("output", "reasoning")))
    took = [step.seconds for step in steps if step.seconds is not None]
    return ", ".join(filter(None, (words.plural(len(steps), "call"), f"{words.plural(tokens, 'token')} in", f"{words.number(out)} out",
                                   words.money(math.fsum(step.cost for step in steps), "usd"), words.duration(math.fsum(took) if took else None))))
