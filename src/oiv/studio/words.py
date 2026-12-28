"""How numbers, times and findings read on a page."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from oiv import guide
from oiv.redact import redact

# What a finding is called. The last two are what a note found, which is no outcome.
OUTCOMES = {"match": "Matches", "differs": "Differs", "unclear": "Can\u2019t tell", "not-enough": "Too little yet", "cannot": "Can\u2019t run",
            "same": "Same", "other": "Not the same"}
DECIDES = ("text-audit", "proof")  # the methods whose finding is an outcome. The others are notes beside them
PROOF_OUTCOMES = {**OUTCOMES, "match": "Holds", "differs": "Does not hold"}  # a proof holds or does not, where answers match or differ
# What responses are called, by the kinds of `oiv.authentication`.
KINDS = {"one-word": "One-word prompts", "first-word": "Texts to continue", "hamming-full": "Random texts", "hamming-50": "Short tasks",
         "text": "Text", "code": "Code", "tools": "Tool calls", "other": "Prompts"}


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


def listed(one: guide.Listed) -> dict:
    """A mechanism of the guide, as the pages show it."""
    said = lambda text: shown(text)[:1].upper() + shown(text)[1:] or "Not said"
    needs = several([guide.HOLDS[need] for need in one.needs if need in guide.HOLDS]) or "Any response"
    prompts = several([guide.PROMPTS[need] for need in one.needs if need in guide.PROMPTS])
    found = {"id": one.id, "name": shown(one.name), "looks_for": said(one.looks_for), "gives": "Decides" if one.gives == guide.DECIDES else "Note",
             "needs": said(f"{needs}, for {prompts}" if prompts else needs), "runs_on": said(one.runs_on), "cost": said(one.cost)}
    facts = [("Looks for", found["looks_for"]), ("Needs", found["needs"]), ("Runs on", found["runs_on"]), ("Cost", found["cost"])]
    return {**found, "facts": facts + [(name, said(text)) for name, text in (("Measured", one.measured), ("Source", one.source)) if text]}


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


def far(line: float) -> str:
    """How far out a line lies, with a digit after the point only where it takes one."""
    return f"{line:.1f}".removesuffix(".0")


def finding(part: dict, unit: str = "points", beside: bool = False) -> str:
    """What one mechanism measured, in one or two short sentences. `part` is a part of a report, and `unit` is what the reader knows the pointer by.
    With `beside` others can move the pointer too, so it says where this one stands."""
    # An older report gives a distance for the text audit, with no unit that says points, and it is read as a distance further down.
    if part["method"] in ("text-audit", "program") and part.get("unit") == "points" and part["value"] is not None and part["outcome"] != "cannot":
        read = plural(part["answers"], "response")
        if part["outcome"] in ("match", "differs"):
            return f"Enough after {read}, at {points(part['value'])} {unit}."
        if beside:
            return f"It stands at {points(part['value'])} {unit} after {read}."
        return f"{part['why']} The pointer stood at {points(part['value'])} {unit} after {read}."
    if part["outcome"] in ("cannot", "not-enough") or part["value"] is None:
        return part["why"]  # a proof's verifier speaks for itself here
    if part["method"] == "token-count":
        detail, differing = part["detail"], int(part["value"])
        compared = detail.get("compared", 0)
        if not differing:
            return f"The count matches on {'all ' if compared > 1 else ''}{plural(compared, 'prompt')}."
        text = f"The count differs on {number(differing)} of {plural(compared, 'prompt')}"
        first = next(iter((detail.get("examples") or {}).values()), None)
        text += f", for example {first[1]} where the real model counts {first[0]}." if first else "."
        return text + (f" OIV allows up to {number(int(part['mark']))}." if part["mark"] else "")
    return f"Distance {distance(part['value'])}. Responses of the real model stay under {distance(part['mark'])}."


# What keeps a proof from counting for a model, by the words `proofs.lacks` has for it. Each says what was found and what is missing.
PROOF_LACKS = {
    "host": "The proof holds, but only for what the host sent with it. Your settings file names no model you trust.",
    "unused": "The proof holds, but its verifier did not say that it compared it with the model you trust.",
    "other": "The proof covers another model than the one you trust. It proves nothing about the model you trust.",
    "consistent": "The response fits what the proof commits to, but one response is too few to judge.",
    "not-passed": "The verifier accepts the proof, but the response did not pass. That accuses nobody.",
    "alarm": "The verifier accepts the proof, but the response lies far past the bar it sets.",
}
PROOF_WEAK = {"toys allowed": "The proof holds with toys allowed, and a toy never counts for a model."}  # by what a verifier calls weak
ONE_ANSWER = "A proof speaks for this one response and says nothing about other responses of the same host."


def proved(part: dict, outcome: str) -> str:
    """What a proof says of one answer, and what it does not say. `part` is the proof's part of a report."""
    lacks, weak = part["detail"].get("lacks"), part["detail"].get("weak")
    if outcome == "differs":
        said = ["The proof does not hold for this response. OIV cannot say why."]
    elif not isinstance(lacks, list):  # a report from before a proof was held against what its owner trusts
        said = ["The proof held, but this report does not say what OIV compared it with." if outcome == "match" else
                "This report does not say what kept the proof from counting."]
    elif outcome == "match":
        said = ["The proof holds for the model you trust. This response fits that model, within the limits its verifier names."]
    else:
        said = [PROOF_LACKS[one] for one in lacks if one in PROOF_LACKS]
        said += [PROOF_WEAK.get(one) or f"The proof holds, but its verifier names a limit that keeps it from counting ({one.rstrip('. ')})."
                 for one in (weak if isinstance(weak, list) else []) if isinstance(one, str)]
    return " ".join([*said, ONE_ANSWER])


NOT_ENOUGH = "The evidence was not enough for a result."  # said of an authentication, where more responses can come in after a run


def conclusion(report: dict, who: str = "The authenticator") -> str:
    """The outcome of a report in one or two sentences. It says what was seen and accuses nobody.
    Where a report rests on more than one reference, it names those the outcome comes from.
    `who` ended the authentication a report came from. A page that may not name one says "Somebody"."""
    proof = next((part for part in report["mechanisms"] if part["method"] == "proof"), None)
    if proof is not None:
        return proved(proof, report["outcome"])
    decides = [part for part in report["mechanisms"] if part["method"] in DECIDES or part["method"] == "program" and not part.get("note")]
    gave = [part for part in decides if part["outcome"] == report["outcome"]]
    named = [held for held in report["reference"] if held["id"] in {part.get("reference") for part in gave}]
    if not named and any(part["method"] == "program" for part in gave):  # a program judges by itself and names no reference
        against = "the claimed model"
    else:
        against = " and ".join(dict.fromkeys(shown(held["label"]) for held in named or report["reference"])) or "what it compared with"
    if report["outcome"] == "match":
        return f"OIV found no difference from {against}."
    if report["outcome"] == "differs":
        return f"OIV found a difference from {against}. It cannot say why. The host may run another version, another setup or another model."
    sent = report.get("authentication")
    sent = sent if isinstance(sent, dict) else {}
    if sent.get("held_back") in ("match", "differs"):
        return f"The evidence said {OUTCOMES[sent['held_back']]}. {who} held it back."
    if sent and not report["mechanisms"]:
        return f"{who} sent this result before OIV compared anything."
    if not decides and any(part["method"] == "program" for part in report["mechanisms"]):
        return "Only notes ran, and a note decides nothing."
    if not decides and report["mechanisms"]:
        return f"Nothing {'that ran' if sent else 'you chose'} reads the responses themselves. What a host says about itself decides nothing."
    if any(part["outcome"] == "not-enough" for part in decides):
        return NOT_ENOUGH if sent else "The responses ran out before the evidence was enough."
    return "OIV had too little to compare."


# Why a reading passed an answer over, by the words `oiv.evidence` has for it. Answers that came after the stop are no part of it.
PASSED_OVER = {"failed": "that failed", "a question the reference does not hold": "to prompts OIV has nothing to compare with",
               "asked with other settings": "sent with other settings", "enough of this question": "to prompts that already had their share"}
AFTER_THE_STOP = "after the stop"


def passed_over(passed: dict) -> str:
    """The answers a reading did not count, as in "2 that failed and 3 sent with other settings". Nothing when it counted all it saw."""
    return several([f"{number(count)} {PASSED_OVER.get(why, 'for another reason')}" for why, count in passed.items() if why != AFTER_THE_STOP and count])


def chance(line: float) -> str:
    """How often at most a host that serves what the reference holds ends beyond a line on the other side, as in "1 time in 100"."""
    return f"1 time in {number(round(10 ** (line / 10)))}"


def often(share: float) -> str:
    """A share as somebody says it, as in "3 times in 10"."""
    tenths = round(share * 10)
    return f"{plural(tenths, 'time')} in 10" if tenths and abs(share * 10 - tenths) < 1e-9 else f"{share:.0%} of the time"


def reach(outcome: str, line: float | None, share: float | None) -> str:
    """How far a result goes, in one or two short sentences. Nothing for a reading that ended between its lines.
    Without a `line` nobody can say how often the result comes by chance. `share` is what the text audit looks for, where nothing else can decide."""
    if outcome == "match":
        return "This result can miss a small change." + (f" OIV looks for hosts that give unusual responses {often(share)} or more." if share is not None else "")
    return f"A host that serves the same model gets this result at most {chance(line)}." if outcome == "differs" and line is not None else ""


def by_hand(some: bool = False, who: str = "The buyer") -> str:
    """What a reader has to know of a pick by hand, which takes the place of the chance. `some` when OIV drew the other responses."""
    return f"{who} picked {'some of ' if some else ''}these responses by hand. A pick by hand can make an honest host look different."


def moves(steps: list[float]) -> str:
    """How many responses moved the pointer each way, as in "44 up, 6 down"."""
    up, down = sum(step > 0 for step in steps), sum(step < 0 for step in steps)
    still = len(steps) - up - down
    return f"{number(up)} up, {number(down)} down" + (f", {number(still)} not at all" if still else "")


def usual(held: dict, even: float) -> str:
    """How often the real model gives a response like this one. `held` comes from `behind.beside`, and under `even` a response is unusual."""
    if held["words"]:
        return f"The real model said this in {number(held['same'])} of {plural(held['held'], 'response')}." if held["same"] else \
            f"The real model never said this in {plural(held['held'], 'response')}."
    own = f"of the real model's own {plural(held['held'], 'response')} look"
    if held["rarer"] < even * held["held"]:
        return f"{'Only ' + number(held['rarer']) if held['rarer'] else 'None'} {own} this unusual."
    return f"{number(held['rarer'])} {own} no more usual than this one."


def by_lot(low: float, high: float, place: float, even: float) -> str:
    """Why a response moved the pointer the other way than most responses equal to it do. Nothing when it did not."""
    if (place < even) == ((low + high) / 2 < even):
        return ""
    return f"Many responses equal this one. OIV draws lots for a place among equals, and this draw came out {'low' if place < even else 'high'}."


def took(report: dict) -> str:
    """How many of the answers a verification read, in one short sentence. Nothing for one that read none."""
    read, total = report.get("answers"), report.get("total")
    if not isinstance(read, int) or not isinstance(total, int) or isinstance(read, bool) or read < 1 or total < read:
        return ""
    if any(part["method"] == "proof" for part in report["mechanisms"]):
        return ""
    if report["outcome"] in ("match", "differs"):
        return f"Enough after {number(read)} of {plural(total, 'response')}."
    return f"Read {'all ' if read == total and total > 1 else ''}{plural(read, 'response')}." if read == total else f"Read {number(read)} of {plural(total, 'response')}."


def history(record: list[dict], unit: str = "points") -> list[dict]:
    """Every step of an authentication as a sentence, with what was done and when. `unit` is what the reader knows the pointer by."""
    lines, sent, said = [], False, "unclear"
    for step in record:
        did, held_back = step["did"], False
        if did == "sent":
            count = f"{number(step['count'])} more" if sent else f"{number(step['count'])} of {plural(step['of'], 'response')}"
            text, sent = f"The buyer sent {count}, picked {step['how']}.", True
        elif did == "ran":
            on = plural(step["of"], "response") if step["read"] == step["of"] else f"{number(step['read'])} of {plural(step['of'], 'response')}"
            text = f"The authenticator ran {several(step['mechanisms'])} on {on}. "
            text += "It moves no pointer." if step["after"] is None else f"The pointer moved from {points(step['before'])} to {points(step['after'])} {unit}."
            said = step["outcome"]
        elif did == "asked":
            text = f"The authenticator asked for {number(step['count'])} more response{'' if step['count'] == 1 else 's'}."
        else:
            held_back = step["outcome"] != said
            text = (f"The evidence said {OUTCOMES[said]}. The authenticator held it back and sent {OUTCOMES[step['outcome']]}." if held_back else
                    f"The authenticator sent the result {OUTCOMES[step['outcome']]}.")
        lines.append({"did": did, "at": minute(step["at"]), "text": text})
    return lines
