"""Turns sessions and readings into what the pages show.

Every string that came from a data folder is redacted here before a template sees it,
and host names are replaced here while presenting.
"""
from __future__ import annotations

import json
import math
from collections import OrderedDict
from datetime import datetime

from oiv.pipeline import Outcome, Scored, Workspace
from oiv.redact import redact
from oiv.score.calibrate import NOTHING_YET
from oiv.score.decibans import EVEN, FEW, LABEL_AT, NOBODY
from oiv.score.wording import distance, ledgers, limits
from oiv.sessions.probe_runs import BUCKETS, places

PER_PAGE = 50
ROW_COLUMNS, ROW_HOLES = 48, 8
PAGE_COLUMNS, PAGE_HOLES = 96, 10
SHOWN_TOKENS = 6

LABELS = {
    "ts": "Sent at", "t": "Test", "q": "Question", "status": "HTTP status", "s": "Seconds to answer", "a": "Answer",
    "fin": "Finish reason", "pt": "Prompt tokens", "ct": "Answer tokens", "rt": "Reasoning tokens",
    "msat": "Cost in millisats", "cost": "Cost in dollars", "model": "Model reported", "prov": "Provider reported",
    "fp": "System fingerprint", "id": "Response id", "r": "Reasoning text", "lp": "Token probabilities", "err": "Error",
}
MECHANISMS = {
    "token-count": "Compares the prompt token count the host reported with the reference's count for the same prompt.",
    "first-token": "Compares the probabilities the host reported for the first answer token with the reference's, in nats.",
    "text-audit": "Compares the host's answers with the reference's answers to the same questions, as distributions.",
}
STATISTICS = {"one-word": "one-word answers", "hamming-50": "first 50 characters", "first-word": "first words",
              "hamming-full": "whole answers"}
OUTCOMES = {"match": "Matches", "differs": "Differs", "not-enough": "Not enough yet"}
KINDS = {"maker-api": "Answers from the maker's own service",
         "own-gpu": "Answers from weights run on a machine the reference's builder controls"}
WEIGHS_NOTHING = {
    NOTHING_YET: "too little could be compared yet", NOBODY: f"there are {NOBODY}", FEW: f"there are {FEW}", EVEN: EVEN,
}
EXPLAINED = {
    "reference": "Other sessions are compared with this session's answers, so it is not scored against itself.",
    "no-reference": "Sessions are scored against a reference for the same model and reasoning mode. None is loaded for this one.",
    "pending": "This session is waiting to be replayed through the rules.",
    "unreadable": "Something in this session's file could not be read, so the session was not replayed and counts for "
                  "nothing in any other session's reading. Mend the file and it is read again.",
}


# small wording helpers ------------------------------------------------------------------
def number(value) -> str:
    return f"{value:,}" if isinstance(value, int) else f"{value:,.1f}"


def how_often(count: int) -> str:
    """A count of times the way a sentence says it, as in "once" and "3 times"."""
    return "once" if count == 1 else f"{number(count)} times"


def money(cost, unit) -> str:
    if not cost or not unit:
        return ""
    return f"{cost / 1000:,.1f} sats" if unit == "msat" else f"${cost:,.4f}"


def weight(db) -> str:
    if db is None:
        return ""
    return "0 dB" if abs(db) < 0.05 else f"{db:+.1f} dB"


def _moment(ts, tz=None) -> datetime | None:
    """The moment a number of seconds since 1970 names. None for a number no calendar holds,
    such as a time written in milliseconds, and for anything that is not a number."""
    try:
        return datetime.fromtimestamp(ts, tz)
    except (OverflowError, OSError, ValueError, TypeError):
        return None


def when(ts, tz=None) -> str:
    if ts is None:
        return ""
    moment = _moment(ts, tz)
    return f"{moment.day} {moment.strftime('%B %Y, %H:%M')}" if moment else _plain(ts)


def day(ts, tz=None) -> str:
    moment = _moment(ts, tz)
    return f"{moment.day} {moment.strftime('%B %Y')}" if moment else "Undated"


def duration(seconds) -> str:
    if seconds is None:
        return ""
    seconds = int(seconds)
    if seconds >= 3600:
        return f"{seconds // 3600} h {seconds % 3600 // 60} min"
    if seconds >= 60:
        return f"{seconds // 60} min {seconds % 60} s"
    return f"{seconds} s"


def excerpt(text, limit: int) -> str:
    if not text:
        return ""
    flat = " ".join(str(text).split())
    return flat if len(flat) <= limit else flat[:limit - 1] + "\u2026"


def _plain(value) -> str:
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def _safe(value, name=None):
    """A stored value with its secrets masked, judged together with the name it was stored under."""
    return redact(value) if name is None else redact({name: value})[name]


def counts(firing: Scored) -> str:
    """Where a reading's weight came from, in words."""
    if firing.outcome not in ("match", "differs") or not (firing.same[1] or firing.other[1]):
        return ""
    verb = "Matched" if firing.outcome == "match" else "Differed"
    return (f"{verb} at this point in {firing.same[0]} of {firing.same[1]} sessions on the reference's own service "
            f"and in {firing.other[0]} of {firing.other[1]} others.")


def caution(firing: Scored) -> str:
    """The rates a weight was worked out from, and why a reading weighs nothing when it does."""
    lines = []
    if firing.p_same is not None and firing.p_other is not None and firing.note != EVEN:
        lines.append(f"Taken at the cautious end of their ranges, those rates are {firing.p_same:.2f} and {firing.p_other:.2f}.")
    if firing.note:
        lines.append(f"The reading weighs nothing here, because {WEIGHS_NOTHING.get(firing.note, firing.note)}.")
    return " ".join(lines)


# the activity strip ---------------------------------------------------------------------
def _column(ts: float, session, columns: int) -> int:
    span = ((session.ended or 0) - (session.started or 0)) or 1.0
    return max(0, min(columns - 1, int((ts - session.started) / span * columns)))


def strip(session, marks: list, columns: int, rows: int) -> dict:
    """Activity over a session's span as columns of holes, with failures and rule firings marked."""
    group = max(1, BUCKETS // columns)
    busy = [sum(session.activity[i * group:(i + 1) * group]) for i in range(columns)]
    failed = [any(session.failures[i * group:(i + 1) * group]) for i in range(columns)]
    fired = [0] * columns
    for ts in marks:
        if ts is not None and session.started is not None:
            fired[_column(ts, session, columns)] += 1
    most = max(busy, default=0)
    cells = [{"lit": math.ceil(rows * b / most) if most and b else 0, "failed": failed[i], "fired": fired[i]}
             for i, b in enumerate(busy)]
    label = (f"Activity over the session in {columns} steps. Busiest step: {most} prompts. "
             f"{sum(failed)} with failed prompts. A rule fired {how_often(sum(fired))}.")
    return {"columns": cells, "rows": rows, "label": label}


# names ----------------------------------------------------------------------------------
class Namer:
    """Names sessions, and hides host names in any stored text while presenting."""

    def __init__(self, workspace: Workspace, presenting: bool):
        self._workspace, self.presenting = workspace, presenting
        self._masker = workspace.masker() if presenting else None

    def title(self, session_id: str) -> tuple[str, str]:
        title, second = self._workspace.titles[session_id]
        return (self._masker.label(title), second) if self._masker else (title, second)

    def text(self, value, name: str | None = None) -> str:
        """Any stored value as text, with secrets masked, and host names hidden while presenting.

        Secrets are masked in the value as it was stored, before it is written out as text,
        because some are known only by the name they are kept under. Give the value's own
        name where it has one.
        """
        text = _plain(_safe(value, name))
        return self._masker.scrub(text) if self._masker else text

    def column(self, value, name: str) -> str:
        """One column of a proxy record as text. While presenting, a column that names a host is hidden whole."""
        text = _plain(_safe(value, name))
        return self._masker.column(name, text) if self._masker else text

    def path(self, path) -> str:
        """A file the config names. While presenting, only its own name is shown, since the
        folders above it name the machine and the person who uses it."""
        if not path:
            return ""
        return self.text(path.name if self._masker else str(path))

    def file(self, session) -> str:
        """Where a session's file lies.

        While presenting, only the part below its source's runs folder is shown, since the
        folders above it name the machine and the person who uses it.
        """
        if not self._masker:
            return self.text(str(session.path))
        below = session.path.name
        for source in self._workspace.config.sources:
            if source.name == session.source and session.path.is_relative_to(source.runs):
                below = str(session.path.relative_to(source.runs))
        return self.text(below)


# the sessions list ----------------------------------------------------------------------
def _slowest(workspace: Workspace) -> str | None:
    rules = [r for r in workspace.rules.rules if r.every > 1]
    return max(rules, key=lambda r: r.every).name if rules else None


def _why(outcome: Outcome, measured: str, label_at: float) -> list[str]:
    """Where a session's result comes from, one sentence to a line."""
    lead = outcome.lead
    if lead is None:
        return []
    if not outcome.db:
        return ["No reading has a weight yet."]
    source = f'the rule "{lead.rule}", which measured {measured} over {number(lead.answers)} answers.'
    if abs(outcome.db) < label_at:
        return [f"No reading reaches the {label_at:g} dB a label needs.", f"The strongest comes from {source}"]
    lines = [f"The result comes from {source}"]
    latest = {f.rule: f for f in outcome.firings}
    aside = [f for f in latest.values() if f is not lead and f.db >= label_at] if outcome.db < 0 else []
    lines += [f'The rule "{f.rule}" reads {weight(f.db)} toward a match.' for f in aside]
    if aside:
        lines.append(f"A reading of {label_at:g} dB or more toward a difference outranks every reading toward a match, "
                     "because each mechanism looks at another property of a host.")
    trail = outcome.trail
    reached = next((step for step in trail if step["kind"] in ("match", "differs")), None)
    if reached:
        lines.append(f"The session first reached a label {'at' if reached.get('exact', True) else 'by'} prompt {number(reached['turn'] + 1)}.")
        since = len(trail) - 1
        while since > 0 and trail[since - 1]["kind"] == trail[-1]["kind"]:
            since -= 1
        if trail[since] is not reached:
            lines.append(f"It has read as a {'match' if trail[-1]['kind'] == 'match' else 'difference'} since prompt "
                         f"{number(trail[since]['turn'] + 1)}{'' if trail[since].get('exact', True) else ' at the latest'}.")
    return lines


def verdict_view(outcome: Outcome, label_at: float = LABEL_AT) -> dict:
    lead = outcome.lead
    measured = distance(lead.mechanism, lead.value, lead.mark, lead.detail) if lead else ""
    return {
        "kind": outcome.verdict.kind, "text": outcome.verdict.text, "weight": weight(outcome.db), "measured": measured,
        "why": _why(outcome, measured, label_at), "explained": EXPLAINED.get(outcome.verdict.kind, ""),
    }


def _marks(outcome: Outcome, rule: str | None) -> list:
    out = []
    for f in outcome.firings:
        if f.rule == rule:
            out += [f.ts] if f.times == 1 else [f.ts_first, f.ts]
    return out


def asked_model(workspace: Workspace, session, namer: Namer) -> str:
    """The model a session asked for.

    A model named in the config is the user's own word and the same for every session of
    its source, so it tells no host apart and is shown whole. One taken from what the host
    reported is stored text like any other.
    """
    named = any(source.name == session.source and source.model for source in workspace.config.sources)
    return redact(session.claimed_model or "") if named else namer.text(session.claimed_model or "")


def session_row(workspace: Workspace, session, namer: Namer, slowest: str | None) -> dict:
    outcome = workspace.outcomes[session.id]
    title, second = namer.title(session.id)
    facts = [f"{number(session.turns)} prompts", f"{number(session.failed)} failed" if session.failed else "",
             money(session.cost, session.cost_unit)]
    return {
        "id": session.id, "title": title, "second": second, "model": asked_model(workspace, session, namer),
        "facts": ", ".join(f for f in facts if f),
        "samples": [{"prompt": excerpt(namer.text(s.get("prompt") or s.get("question") or ""), 120),
                     "answer": excerpt(namer.text(s.get("answer") or ""), 150)} for s in session.samples],
        "strip": strip(session, _marks(outcome, slowest), ROW_COLUMNS, ROW_HOLES),
        "verdict": verdict_view(outcome, workspace.rules.label_at),
        "error": namer.text(session.error) if session.error else "",  # what kept the file from being read
    }


def sessions_view(workspace: Workspace, namer: Namer) -> dict:
    slowest = _slowest(workspace)
    scored = [o for o in workspace.outcomes.values() if o.role == "scored"]
    tally = OrderedDict()
    for outcome in workspace.outcomes.values():
        tally[outcome.verdict.text] = tally.get(outcome.verdict.text, 0) + 1
    return {
        "rows": [session_row(workspace, s, namer, slowest) for s in workspace.sessions],
        "total": len(workspace.sessions), "scored": len(scored), "pending": len(workspace.pending), "slowest": slowest,
        "tally": sorted(tally.items(), key=lambda kv: -kv[1]),
    }


def sidebar(workspace: Workspace, namer: Namer, current: str | None = None) -> list[dict]:
    """Recent sessions grouped by the day they started, newest first."""
    days: OrderedDict[str, list[dict]] = OrderedDict()
    for session in workspace.sessions:
        title, _ = namer.title(session.id)
        moment = _moment(session.started)
        clock = moment.strftime("%H:%M") if moment else ""
        days.setdefault(day(session.started), []).append(
            {"id": session.id, "title": title, "clock": clock, "current": session.id == current,
             "kind": workspace.outcomes[session.id].verdict.kind})
    return [{"day": name, "sessions": sessions} for name, sessions in days.items()]


# one session ----------------------------------------------------------------------------
def _spark(firings: list[Scored]) -> dict | None:
    """A rule's readings and their marks over the session, as points in a 100 by 32 box."""
    points = [(f.count_last, f.value, f.mark) for f in firings if f.value is not None and f.mark is not None]
    if len(points) < 2:
        return None
    values = [v for _, v, _ in points] + [m for _, _, m in points]
    low, high = min(values), max(values)
    span, reach = (high - low) or 1.0, (points[-1][0] - points[0][0]) or 1.0
    place = lambda x, y: f"{100 * (x - points[0][0]) / reach:.2f},{30 - 28 * (y - low) / span:.2f}"
    return {
        "line": " ".join(place(x, v) for x, v, _ in points), "marks": " ".join(place(x, m) for x, _, m in points),
        "label": f"{len(points)} readings from {points[0][1]:.3g} to {points[-1][1]:.3g}, with the mark at {points[-1][2]:.3g} at the end",
    }


def _how(firing: Scored, reference, namer: Namer) -> list[str]:
    """How a reading was measured, one fact per line."""
    detail, lines = firing.detail or {}, []
    if firing.mechanism == "text-audit":
        names = {}
        for test, spec in (reference.tests or {}).items():
            for statistic in spec.get("statistics", []):
                key = test if statistic in ("one-word", "hamming-full") else f"{test}.{'p50' if statistic == 'hamming-50' else 'fw'}"
                names[key] = f"{STATISTICS[statistic]} of test {test}"
        for key, z in (detail.get("z") or {}).items():
            lines.append(f"Distance on {names.get(key) or namer.text(key)}: {z:+.2f} baseline spreads.")
        if detail.get("band"):
            lines.append(f"Across 20 halves of the reference the result ran from {detail['band'][0]:.2f} to {detail['band'][1]:.2f}.")
        drawn = detail.get("baseline_runs")      # absent when too little could be compared for a baseline to be drawn
        if drawn is not None and detail.get("baseline") == "honest":
            lines.append(f"The baseline is {drawn} honest runs of the reference, cut to the same answers per question.")
        elif drawn is not None and detail.get("baseline") == "halves":
            lines.append(f"The baseline is {drawn} samples drawn from the reference itself, at the same answers per question.")
        if detail.get("questions") is not None:
            lines.append(f"Questions with two or more answers: {detail['questions']}.")
    elif firing.mechanism == "first-token":
        for test, value in (detail.get("tests") or {}).items():
            lines.append(f"Distance on test {namer.text(test)}: {value:.3f} nats.")
        if detail.get("largest_baseline") is not None:
            lines.append(f"The largest distance in the baseline is {detail['largest_baseline']:.3f} nats, and the mark is 3 times that.")
        if detail.get("honest"):
            lines.append("Honest runs at this size: " + ", ".join(f"{h:.3f}" for h in detail["honest"]) + " nats.")
        if detail.get("questions") is not None:
            lines.append(f"Questions with two or more requests: {detail['questions']}.")
    elif firing.mechanism == "token-count":
        lines.append(f"Questions compared: {detail.get('compared', 0)}.")
        for offset, count in sorted((detail.get("offsets") or {}).items(), key=lambda kv: -kv[1]):
            lines.append(f"{int(offset):+d} tokens on {count} questions.")
        for question, (expected, seen) in (detail.get("examples") or {}).items():
            lines.append(f"{namer.text(question)}: the reference counted {expected} and this host {seen}.")
        if detail.get("variants"):
            lines.append(f"Questions where this host reported more than one count: {detail['variants']}.")
    return lines


def _reading(firing: Scored) -> dict:
    return {
        "prompt": number(firing.turn_last + 1), "since": number(firing.turn_first + 1) if firing.times > 1 else "",
        "times": number(firing.times), "answers": number(firing.answers),
        "measured": distance(firing.mechanism, firing.value, firing.mark, firing.detail),
        "outcome": firing.outcome, "word": OUTCOMES.get(firing.outcome, firing.outcome), "weight": weight(firing.db),
        "same": f"{firing.same[0]} of {firing.same[1]}" if firing.same[1] else "",
        "other": f"{firing.other[0]} of {firing.other[1]}" if firing.other[1] else "",
        "counts": counts(firing), "caution": caution(firing), "final": firing.final,
    }


def _position(ts, session) -> float:
    span = ((session.ended or 0) - (session.started or 0)) or 1.0
    return round(max(0.0, min(100.0, 100 * (ts - session.started) / span)), 3)


def _lane(outcome: Outcome, fired: list[Scored]) -> list[dict]:
    """Where a rule's readings fall along the session's span. A reading held over several firings is a stretch."""
    session, marks = outcome.session, []
    for f in fired:
        if f.ts is None or session.started is None:
            continue
        left = _position(f.ts_first if f.ts_first is not None else f.ts, session)
        marks.append({"left": left, "width": round(_position(f.ts, session) - left, 3), "outcome": f.outcome})
    return marks


def _rules(workspace: Workspace, outcome: Outcome, namer: Namer) -> list[dict]:
    blocks = []
    for rule in workspace.rules.rules:
        fired = [f for f in outcome.firings if f.rule == rule.name]
        latest = fired[-1] if fired else None
        blocks.append({
            "name": rule.name, "mechanism": rule.mechanism, "what": MECHANISMS.get(rule.mechanism, ""),
            "skipped": outcome.skipped.get(rule.name, ""), "times": how_often(sum(f.times for f in fired)),
            "latest": _reading(latest) if latest else None, "how": _how(latest, outcome.reference, namer) if latest else [],
            "readings": [_reading(f) for f in reversed(fired)], "spark": _spark(fired), "lane": _lane(outcome, fired),
            "leads": bool(latest and outcome.lead is latest),
        })
    return blocks


def _trail(outcome: Outcome) -> list[dict]:
    """The running result as stretches of the session's span."""
    session, steps = outcome.session, [s for s in outcome.trail if s.get("ts") is not None]
    if not steps or session.started is None:
        return []
    edges = [_position(s["ts"], session) for s in steps] + [100.0]
    out = [{"left": 0.0, "width": edges[0], "kind": "not-enough", "weight": ""}] if edges[0] > 0 else []
    for i, s in enumerate(steps):
        if edges[i + 1] > edges[i]:
            out.append({"left": edges[i], "width": round(edges[i + 1] - edges[i], 3), "kind": s["kind"], "weight": weight(s["db"])})
    return out


def turn_row(turn, namer: Namer) -> dict:
    shown = turn.answer if turn.ok else (turn.error or "")
    return {
        "index": turn.index, "number": number(turn.index + 1), "ok": turn.ok, "test": namer.text(turn.test or ""),
        "question": namer.text(turn.question or ""), "prompt": excerpt(namer.text(turn.prompt or turn.question or ""), 90),
        "answer": excerpt(namer.text(shown or ""), 110), "status": turn.status,
        "tokens": f"{turn.prompt_tokens} + {turn.completion_tokens} tokens" if turn.ok and turn.prompt_tokens is not None else "",
        "seconds": f"{turn.seconds:.1f} s" if turn.seconds is not None else "",
    }


def _yes(value):
    """True and False in words. Any other value is left as it is."""
    return "yes" if value is True else "no" if value is False else value


def session_view(workspace: Workspace, outcome: Outcome, turns: list, page: int, namer: Namer) -> dict:
    session, reference = outcome.session, outcome.reference
    title, second = namer.title(session.id)
    pages = max(1, math.ceil(session.turns / PER_PAGE))
    models = ", ".join(f"{namer.text(name)} on {number(count)}" for name, count in sorted(session.models.items(), key=lambda kv: -kv[1]))
    tests = ", ".join(f"{namer.text(name)} {number(count)}" for name, count in sorted(session.tests.items()))
    lasted = duration(session.ended - session.started) if session.started is not None and session.ended is not None else ""
    facts = [
        ("Model", asked_model(workspace, session, namer) or "Not recorded"), ("Model the host reported", models or "Not recorded"),
        ("Reasoning", "on" if session.reasoning else "off"), ("Started", when(session.started) or "Not recorded"),
        ("Lasted", lasted or "Not recorded"),
        ("Prompts", f"{number(session.turns)}, of which {number(session.failed)} failed"),
        ("Answers by test", tests or "Not recorded"),
        ("Tokens", f"{number(session.prompt_tokens)} in prompts and {number(session.completion_tokens)} in answers"),
        ("Token probabilities", f"returned with {number(session.with_probabilities)} of {number(session.ok)} answers"),
        ("Cost", money(session.cost, session.cost_unit) or "Not recorded"),
    ]
    route = [(key.replace("_", " ").capitalize(), namer.text(_yes(value), key))
             for key, value in (session.route_info or {}).items() if value not in (None, "")]
    route.append(("File", namer.file(session)))
    about = None
    if reference is not None:
        known = reference.facts
        honest = known.get("honest_answers") or []
        sizes = ", ".join(number(n) for n in sorted(set(honest)))
        days = list(dict.fromkeys(d for d in (day(known.get("first")), day(known.get("last"))) if d != "Undated"))
        about = {
            "label": reference.label, "kind": KINDS.get(reference.kind, reference.kind), "model": reference.model,
            "reasoning": "on" if reference.reasoning else "off", "answers": f"{number(known.get('answers', 0))} answers",
            "collected": " to ".join(days),
            "honest": f"{len(honest)} honest run{'' if len(honest) == 1 else 's'}" + (f" of {sizes} answers" if honest else ""),
            "weights": reference.weights or "", "limits": limits(reference),
            "ledgers": ledgers(reference, outcome.db) if outcome.role == "scored" else [],
        }
    scored = outcome.role == "scored" and outcome.replayed
    return {
        "id": session.id, "title": title, "second": second, "facts": facts, "route": route, "role": outcome.role,
        "verdict": verdict_view(outcome, workspace.rules.label_at), "reference": about,
        "label_at": f"{workspace.rules.label_at:g}", "cap": f"{workspace.rules.cap:g}",
        "strip": strip(session, [], PAGE_COLUMNS, PAGE_HOLES), "trail": _trail(outcome) if scored else [],
        "span": (when(session.started), when(session.ended)), "rules": _rules(workspace, outcome, namer) if scored else [],
        "turns": [turn_row(turn, namer) for turn, _ in turns], "page": page, "pages": pages,
        "first": number((page - 1) * PER_PAGE + 1), "last": number(min(page * PER_PAGE, session.turns)),
        "total": number(session.turns), "empty": session.turns == 0,
        "error": namer.text(session.error) if session.error else "",  # what kept the file from being read
    }


# one interaction ------------------------------------------------------------------------
def probability_bars(lp) -> list[dict]:
    """The probabilities a host returned, per answer token, as percentages. What is not in
    the shape the format gives is left out, the way the mechanisms leave it out."""
    out = []
    for chosen, value, listed in places(lp):
        listed = listed or ({chosen: value} if value is not None else {})
        options = [{"token": token, "percent": 100 * math.exp(min(nats, 0.0)), "chosen": token == chosen, "nats": nats}
                   for token, nats in listed.items()]
        out.append({"chosen": chosen, "options": options})
    return out


def fields(record: dict, namer: Namer | None = None) -> list[dict]:
    """Every field a record holds, in the order it was saved, under its stored name."""
    text = namer.text if namer else lambda value, name=None: _plain(_safe(value, name))
    rows = []
    for key, value in record.items():
        if key == "lp" and isinstance(value, list):
            # Tokens are counted and never listed here, since in a row they can spell out what is masked elsewhere.
            shown = raw = f"{len(value)} answer tokens with probabilities"
        elif key == "ts" and isinstance(value, (int, float)):
            shown, raw = when(value), _plain(value)
        else:
            shown = text(value, str(key))
            raw = excerpt(shown, 60)
            if value is None:
                shown = "Not recorded"
        rows.append({"key": str(key), "label": LABELS.get(key, str(key)), "value": shown, "raw": raw,
                     "long": isinstance(value, str) and (len(value) > 80 or "\n" in value)})
    return rows


def _table(row: dict | None, namer: Namer) -> list[tuple[str, str]]:
    return [(str(key), namer.column(value, str(key))) for key, value in (row or {}).items() if value is not None]


def _token(text: str, namer: Namer) -> str:
    """A token made visible: spaces and line breaks would otherwise vanish on the page."""
    return namer.text(text).replace(" ", "\u2423").replace("\n", "\u21b5")


def turn_view(outcome: Outcome, turn, record: dict, lifecycle: dict | None, has_proxy: bool, namer: Namer) -> dict:
    session = outcome.session
    title, _ = namer.title(session.id)
    settings = ", ".join(f"{key.replace('_', ' ')} {value}" for key, value in (turn.settings or {}).items())
    proxy = None
    if lifecycle:
        proxy = {
            "request": _table(lifecycle.get("request"), namer), "usage": _table(lifecycle.get("usage"), namer),
            "attempts": [_table(a, namer) for a in lifecycle.get("attempts", [])],
            "events": [_table(e, namer) for e in lifecycle.get("events", [])],
        }
    listed = probability_bars(record.get("lp"))
    # Tokens are masked one at a time, which misses a secret or a host name cut across several of them.
    # So the answer they spell is tried whole first, and if anything in it is masked the list is left out.
    spelled = "".join(str(b["chosen"]) for b in listed)
    hidden = namer.text(spelled) != spelled
    bars = [] if hidden else [
        {"chosen": _token(b["chosen"], namer),
         "options": [{"token": _token(o["token"], namer), "percent": o["percent"], "shown": f"{o['percent']:.1f}%",
                      "chosen": o["chosen"]} for o in b["options"]]}
        for b in listed]
    return {
        "session": session.id, "title": title, "index": turn.index, "number": number(turn.index + 1),
        "total": number(session.turns), "ok": turn.ok, "status": turn.status, "question": namer.text(turn.question or ""),
        "test": namer.text(turn.test or ""), "prompt": namer.text(turn.prompt) if turn.prompt else "", "settings": settings,
        "answer": namer.text(turn.answer or "") if turn.ok else "", "error": namer.text(turn.error or "") if not turn.ok else "",
        "reasoning": namer.text(turn.reasoning) if turn.reasoning else "",
        "bars": bars[:SHOWN_TOKENS], "more_bars": bars[SHOWN_TOKENS:], "bars_hidden": hidden, "tokens": number(len(listed)),
        "fields": fields(record, namer), "proxy": proxy, "has_proxy": has_proxy,
        "previous": turn.index - 1 if turn.index > 0 else None,
        "next": turn.index + 1 if turn.index + 1 < session.turns else None,
        "page": turn.index // PER_PAGE + 1,
    }


# the rules ------------------------------------------------------------------------------
def _ordinal(n: int) -> str:
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def _span_words(name: str, span) -> str | None:
    if span.min is None and span.max is None:
        return None
    if span.min is not None and span.max is not None:
        return f"{name} from {span.min:g} to {span.max:g}"
    return f"{name} of {span.min:g} or more" if span.min is not None else f"{name} of {span.max:g} or fewer"


def rules_view(workspace: Workspace, namer: Namer | None = None) -> dict:
    blocks = []
    for rule in workspace.rules.rules:
        on = rule.when
        conditions = [c for c in (
            "the prompt's test is " + " or ".join(on.tests) if on.tests else None,
            _span_words("prompt tokens", on.prompt_tokens), _span_words("answer tokens", on.answer_tokens),
            _span_words("prompts so far", on.session_turns), _span_words("tokens so far", on.session_tokens),
            None if on.probabilities is None else ("the host returned token probabilities" if on.probabilities
                                                   else "the host returned no token probabilities"),
        ) if c]
        ran = sum(1 for o in workspace.outcomes.values() if any(f.rule == rule.name for f in o.firings))
        skipped = sum(1 for o in workspace.outcomes.values() if rule.name in o.skipped)
        blocks.append({
            "name": rule.name, "mechanism": rule.mechanism, "what": MECHANISMS.get(rule.mechanism, ""),
            "fires": "Fires on every answer" if rule.every == 1 else f"Fires on every {_ordinal(rule.every)} answer",
            "window": "and reads every answer so far" if rule.window is None else (
                "and reads that answer alone" if rule.window == 1 else f"and reads the latest {rule.window} answers"),
            "conditions": conditions, "ran": number(ran), "skipped": number(skipped),
        })
    return {
        "rules": blocks, "text": workspace.rules.text,
        "path": namer.path(workspace.rules.path) if namer else str(workspace.rules.path or ""),
        "label_at": f"{workspace.rules.label_at:g}", "cap": f"{workspace.rules.cap:g}", "digest": workspace.rules.digest,
    }
