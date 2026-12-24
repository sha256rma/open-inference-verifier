"""How numbers, times and findings read on a page."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from oiv.redact import redact

# What a finding is called. The last two are what a note found, which is no outcome.
OUTCOMES = {"match": "Matches", "differs": "Differs", "unclear": "Can\u2019t tell", "not-enough": "Too little yet", "cannot": "Can\u2019t run",
            "same": "Same", "other": "Not the same"}
DECIDES = ("text-audit", "proof")  # the methods whose finding is an outcome. The others are notes beside them
PROOF_OUTCOMES = {**OUTCOMES, "match": "Holds", "differs": "Does not hold"}  # a proof holds or does not, where answers match or differ


def number(value) -> str:
    return f"{value:,}" if isinstance(value, int) else f"{value:,.1f}"


def plural(count: int, word: str) -> str:
    """A count with its word, as in "1 prompt" and "3 prompts"."""
    return f"{number(count)} {word}{'' if count == 1 else 's'}"


def several(names) -> str:
    """Names in a row as a sentence has them, as in "one, two and three"."""
    *most, last = names or [""]
    return f"{', '.join(most)} and {last}" if most else last


def dollars(amount: float | None) -> str:
    """An amount of money with as many digits as it takes to say something."""
    if amount is None:
        return "an unknown amount"
    if amount == 0:
        return "$0"
    if 0 < amount < 0.000001:  # six digits would read as nothing at all
        return "less than $0.000001"
    if amount >= 1:
        return f"${amount:,.2f}"
    digits = 4 if amount >= 0.001 else 6
    return f"${amount:.{digits}f}"


def money(cost, unit) -> str:
    if not cost or not unit:
        return ""
    return f"{cost / 1000:,.1f} sats" if unit == "msat" else dollars(cost)


def moment(ts, tz=None) -> datetime | None:
    """The moment a number of seconds since 1970 names. None for a number no calendar holds,
    such as a time written in milliseconds, and for anything that is not a number."""
    try:
        return datetime.fromtimestamp(ts, tz)
    except (OverflowError, OSError, ValueError, TypeError):
        return None


def when(ts, tz=None) -> str:
    at = moment(ts, tz)
    return f"{at.day} {at.strftime('%B %Y, %H:%M')}" if at else ""


def minute(ts, tz=None) -> str:
    """The same moment in fewer letters, for a table."""
    at = moment(ts, tz)
    return f"{at.day} {at.strftime('%b, %H:%M')}" if at else ""


def day(ts, tz=None) -> str:
    at = moment(ts, tz)
    return f"{at.day} {at.strftime('%B %Y')}" if at else "Undated"


def clock(ts, tz=None) -> str:
    at = moment(ts, tz)
    return at.strftime("%H:%M") if at else ""


def duration(seconds) -> str:
    if seconds is None:
        return ""
    if seconds < 10:
        return f"{seconds:.1f} s"
    seconds = int(seconds)
    if seconds >= 3600:
        return f"{seconds // 3600} h {seconds % 3600 // 60} min"
    return f"{seconds // 60} min {seconds % 60} s" if seconds >= 60 else f"{seconds} s"


def short_path(path) -> str:
    """A file's place, with the reader's own folder written the short way."""
    text, own = str(path), str(Path.home())
    return f"~{text[len(own):]}" if text.startswith(f"{own}/") else text


def size(count: int | None) -> str:
    """The size of a file."""
    if not count:
        return ""
    unit, name = next(((unit, name) for unit, name in ((1_000_000_000, "GB"), (1_000_000, "MB"), (1_000, "KB")) if count >= unit), (1, "bytes"))
    return f"{count / unit:.1f} {name}" if unit > 1 else plural(count, "byte")


def sentence(text) -> str:
    """An error's own words as a sentence. They are written to follow the name of a file or a folder."""
    text = str(text).strip().rstrip(".")
    return f"{text[:1].upper()}{text[1:]}."


def excerpt(text, limit: int) -> str:
    flat = " ".join(str(text or "").split())
    return flat if len(flat) <= limit else flat[:limit - 1] + "\u2026"


def shown(value, name: str | None = None) -> str:
    """Any stored value as text, with its secrets masked.

    Secrets are masked in the value as it was stored, before it is written out as text,
    because some are known only by the name they are kept under. Give the value's own name
    where it has one.
    """
    value = redact(value) if name is None else next(iter(redact({name: value}).values()))
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def short_model(name: str | None) -> str:
    """A model's name without the maker in front of it."""
    return shown((name or "").split("/")[-1])


def distance(value: float) -> str:
    """A distance with two digits after the point, or more when it is close to nothing."""
    text = f"{value:.2f}" if abs(value) >= 0.01 or value == 0 else f"{value:.4f}"
    return text.replace("-", "\u2212")


def points(value: float) -> str:
    """Where the pointer stands, with its sign and one digit after the point."""
    text = f"{value:+.1f}"
    return "0.0" if text in ("+0.0", "-0.0") else text.replace("-", "\u2212")


def finding(part: dict) -> str:
    """What one mechanism measured, in one or two short sentences. `part` is a part of a report."""
    # An older report gives a distance for the text audit, with no unit that says points, and it is read as a distance further down.
    if part["method"] == "text-audit" and part.get("unit") == "points" and part["value"] is not None and part["outcome"] != "cannot":
        read = plural(part["answers"], "answer")
        if part["outcome"] in ("match", "differs"):
            return f"Enough after {read}, at {points(part['value'])} points."
        return f"{part['why']} The pointer stood at {points(part['value'])} points after {read}."
    if part["outcome"] in ("cannot", "not-enough") or part["value"] is None:
        return part["why"]  # a proof's verifier speaks for itself here
    if part["method"] == "token-count":
        detail, differing = part["detail"], int(part["value"])
        compared = detail.get("compared", 0)
        if not differing:
            return f"The count is right on {'all ' if compared > 1 else ''}{plural(compared, 'question')}."
        text = f"The count is off on {number(differing)} of {plural(compared, 'question')}"
        first = next(iter((detail.get("examples") or {}).values()), None)
        text += f", for example {first[1]} tokens where the real model has {first[0]}." if first else "."
        return text + (f" Up to {number(int(part['mark']))} are allowed." if part["mark"] else "")
    return f"Distance {distance(part['value'])}. Honest answers stay under {distance(part['mark'])}."


# What keeps a proof from counting for a model, by the words `proofs.lacks` has for it. Each says what was found and what is missing.
PROOF_LACKS = {
    "host": "The proof holds, but only against the fingerprints the host sent with it, since your config names none that you trust.",
    "unused": "The proof holds, but its verifier did not say that it held it against the fingerprints you trust.",
    "other": "The proof is about other fingerprints than the ones you trust, so this answer is not proved for the weights you trust.",
    "consistent": "The answer is consistent with what the proof commits to, but one answer is too few to judge.",
    "not-passed": "The proof is accepted, but the answer did not pass, which accuses nobody.",
    "alarm": "The proof is accepted, but the answer lies far past the bar its verifier sets.",
}
PROOF_WEAK = {"toys allowed": "The proof holds with toys allowed, and a toy never counts for a model."}  # by what a verifier calls weak
ONE_ANSWER = "A proof speaks for this one answer and says nothing about other answers of the same host."


def proved(part: dict, outcome: str) -> str:
    """What a proof says of one answer, and what it does not say. `part` is the proof's part of a report."""
    lacks, weak = part["detail"].get("lacks"), part["detail"].get("weak")
    if outcome == "differs":
        said = ["The proof does not hold for this answer. This does not say why."]
    elif not isinstance(lacks, list):  # a report from before a proof was held against what its owner trusts
        said = ["The proof held, and this report does not say what it was held against." if outcome == "match" else
                "This report does not say what kept the proof from counting."]
    elif outcome == "match":
        said = ["The proof holds against the fingerprints you trust, so this answer fits what they commit to, within the limits its verifier names."]
    else:
        said = [PROOF_LACKS[one] for one in lacks if one in PROOF_LACKS]
        said += [PROOF_WEAK.get(one) or f"The proof holds, but its verifier names a limit that keeps it from counting, which is {one.rstrip('. ')}."
                 for one in (weak if isinstance(weak, list) else []) if isinstance(one, str)]
    return " ".join([*said, ONE_ANSWER])


def conclusion(report: dict) -> str:
    """The outcome of a report in one or two sentences. It says what was seen and accuses nobody.
    Where a report rests on more than one reference, it names those the outcome comes from."""
    proof = next((part for part in report["mechanisms"] if part["method"] == "proof"), None)
    if proof is not None:
        return proved(proof, report["outcome"])
    decides = [part for part in report["mechanisms"] if part["method"] in DECIDES]
    seen = {part.get("reference") for part in decides if part["outcome"] == report["outcome"]}
    labels = dict.fromkeys(shown(held["label"]) for held in [r for r in report["reference"] if r["id"] in seen] or report["reference"])
    if report["outcome"] == "match":
        return f"These answers look like {' and '.join(labels) or 'the real model'}."
    if report["outcome"] == "differs":
        return (f"These answers do not look like {' or '.join(labels) or 'the real model'}. This does not say why. "
                "The host may run another version, another setup or another model.")
    if not decides and report["mechanisms"]:
        return "Nothing that was chosen reads the answers themselves. What a host reports about itself decides nothing."
    if any(part["outcome"] == "not-enough" for part in decides):
        return "The answers ran out before the evidence was enough."
    return "Too little could be compared."


# Why a reading passed an answer over, by the words `oiv.evidence` has for it. Answers that came after the stop are no part of it.
PASSED_OVER = {"failed": "that failed", "a question the reference does not hold": "to questions the reference does not hold",
               "asked with other settings": "asked with other settings", "enough of this question": "to questions that already had their share"}
AFTER_THE_STOP = "after the stop"


def passed_over(passed: dict) -> str:
    """The answers a reading did not count, as in "2 that failed and 3 asked with other settings". Nothing when it counted all it saw."""
    return several([f"{number(count)} {PASSED_OVER.get(why, 'for another reason')}" for why, count in passed.items() if why != AFTER_THE_STOP and count])


def chance(line: float) -> str:
    """How often at most a host that serves what the reference holds ends beyond a line on the other side, as in "1 time in 100"."""
    return f"1 time in {number(round(10 ** (line / 10)))}"


def took(report: dict) -> str:
    """How many of the answers a verification read, in one short sentence. Nothing for one that read none."""
    read, total = report.get("answers"), report.get("total")
    if not isinstance(read, int) or not isinstance(total, int) or isinstance(read, bool) or read < 1 or total < read:
        return ""
    if any(part["method"] == "proof" for part in report["mechanisms"]):
        return ""
    if report["outcome"] in ("match", "differs"):
        return f"Enough after {number(read)} of {plural(total, 'answer')}."
    return f"Read {'all ' if read == total and total > 1 else ''}{plural(read, 'answer')}." if read == total else f"Read {number(read)} of {plural(total, 'answer')}."


def gauge(part: dict) -> dict | None:
    """Where a value lies on a track, in percent, with the mark at 60. None when nothing was measured."""
    if part["value"] is None or part["outcome"] in ("cannot", "not-enough"):
        return None
    value, mark = float(part["value"]), float(part["mark"] or 0)
    if part["method"] == "token-count":
        compared = max(1, part["detail"].get("compared", 1))
        if not mark:  # any difference at all is over the line, so the line stands at the start
            return {"fill": round(100 * min(1.0, value / compared), 1), "mark": 0}
    fill = 60 * value / mark if mark > 0 else (100 if value > mark else 0)
    return {"fill": round(min(100.0, max(2.0, fill)), 1), "mark": 60}
