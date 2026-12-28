"""Attack. One verified session, one attack on a mechanism that judged it, and what the mechanism makes of honest and attacked sessions.

Nothing is read until somebody presses the button. Then a hundred honest sessions and a
hundred attacked ones are put together and read.

The text audit stops at the first of two lines. Its sessions are read once, up to the farthest
line, and a table says for a few lines how the sessions of each kind would have ended and how
many answers that took. Somebody picks one of the lines, and the next verification reads up to it.

The other mechanisms are notes with a mark. Their sessions land on one line, from close to the
real model to far from it. The slider moves the mark along that line, and both counts follow.

A proof has neither. It is attacked with a changed answer or a changed proof, and its verifier
has to catch that.
"""
from __future__ import annotations

import json
import math
from bisect import bisect_left
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

from fastapi import Depends, FastAPI, Request
from fastapi.responses import RedirectResponse

from oiv import asking, attack
from oiv.authentication import Authentications
from oiv.config import ConfigError
from oiv.library import PROOF, Held, Library, Mechanism, NotALine
from oiv.pipeline import _model
from oiv.references.model import Answer
from oiv.sessions import proofs
from oiv.sessions.probe_runs import Session, load_turns
from oiv.studio import words
from oiv.studio.core import Now, Studio, failure, form, whole
from oiv.verify import DEFAULT_MARKS, SCALE, Judge, line_of

PROBES = "probe-run"  # the kind of session that holds answers to a reference's questions
PICKS = 12  # how many of the newest reports are there to pick from
SHARE = 10  # percent of the calls the slider starts with
# What each kind of altered copy is called. A kind that is not here goes by its own name.
COPIES = {
    "4-bit": "4-bit copy", "8-bit": "8-bit copy", "8-bit-memory": "8-bit attention cache", "smaller-model": "Smaller model", "other-model": "Other model",
    "fine-tune": "Fine-tuned copy", "hidden-prompt": "Hidden prompt", "reasoning-on": "Reasoning switched on",
}
# What the mark of a note is a number of, and what that means.
MARKS = {
    "token-count": ("Prompts that may differ", "How many prompts the host may count differently and still come out the same."),
    "first-token": ("Times the largest honest distance", "How many times further from the reference than any honest run the responses may lie."),
}
VERDICTS = {
    "holds": ("Holds up", "It finds the real model the same and this attack not the same.", ""),
    "strict": ("Too strict", "It finds too many sessions of the real model not the same.", "Move the mark to the right."),
    "loose": ("Too loose", "It finds too many attacked sessions the same.", "Move the mark to the left."),
    "both": ("Too strict and too loose", "It finds the real model not the same and still finds this attack the same.", ""),
}
# What a host could try that sends proofs, and what that means.
CHEATS = {"answer": ("Another response is sent", "OIV changes one letter of the response. The proof stays the same."),
          "proof": ("The proof is forged", "OIV changes one byte of the proof. The response stays the same.")}
# How a verifier ends when it caught a change, by what was changed. Another answer is caught when the proof fails for it or
# when it did not pass. A forged proof is caught only when the proof fails. Holds, consistent, not passed and alarm each say
# that the verifier accepted the changed bytes as a proof, so the change got through.
DID_NOT_PASS = (proofs.NOT_PASSED, proofs.ALARM)
CAUGHT = {"answer": (proofs.FAILED, *DID_NOT_PASS), "proof": (proofs.FAILED,)}
# The picture. Sideways everything is in percent of its width, so it fits any screen, and dots and text keep their size.
LEFT, SPAN = 9, 82  # where the slider's first stop lies and how far it reaches
DOT, ROWS, PITCH = 1.0, 15, 9  # the width of a dot in percent, the rows a lane has, and their distance in pixels
MIDDLE, GAP, HEIGHT = 176, 22, 336
STEPS = 160
COUNTS = (0, 1, 2, 3, 5, 10, 20, 50, 100, 200, 500, 1000)
BESIDE = 4.5  # percent by which a count lies before its own mark, since what lies on the mark passes
BENDS = {"first-token": 1.0}  # up to about here the line is even, and further out it is drawn closer together


# what can be attacked, and with what --------------------------------------------------------
@dataclass(frozen=True)
class Target:
    """A mechanism that measured something in a report."""
    mechanism: Mechanism
    part: dict
    reference: str

    @property
    def method(self) -> str:
        return self.part["method"]

    @property
    def key(self) -> str:
        return f"{self.mechanism.id}:{self.method}"

    @property
    def mark(self) -> float:
        """The mark that is in use now. For the scale it is its line."""
        return line_of(self.mechanism.marks) if self.method == SCALE else self.mechanism.marks.get(self.method, DEFAULT_MARKS[self.method])


def targets(report: dict, library: Library) -> list[Target]:
    known, found = {mechanism.id: mechanism for mechanism in library.mechanisms()}, []
    for part in report.get("mechanisms") or []:
        mechanism = known.get(part.get("mechanism"))
        if mechanism is None or part.get("value") is None or part.get("method") not in attack.NEEDS:
            continue
        # A part says which reference it was judged with. An older report only says whose references were used.
        reference = part.get("reference") or mechanism.reference or next(
            (r["id"] for r in report["reference"] or [] if r["by"] == part.get("by")), None)
        if reference:
            found.append(Target(mechanism, part, reference))
    return found


def on_proof(report: dict, library: Library) -> Mechanism | None:
    """The mechanism that verified a proof for a report, or nothing when the report is about something else."""
    known = {mechanism.id: mechanism for mechanism in library.mechanisms()}
    return next((known[part["mechanism"]] for part in report.get("mechanisms") or [] if part.get("method") == PROOF and part.get("mechanism") in known), None)


def ended(report: dict, mechanism: Mechanism) -> str:
    """How the unchanged original ended with a mechanism, or nothing when the report does not hold that. A report whose proof
    was refused for its fingerprints says nothing about the answer. A report of an earlier version holds no such word, and
    its result says only when the proof failed, since a proof differed then when it did not hold."""
    part = next((part for part in report.get("mechanisms") or [] if part.get("method") == PROOF and part.get("mechanism") == mechanism.id), None) or {}
    found = (part.get("detail") or {}).get("found")
    if found is None and part.get("outcome") == "differs":
        return proofs.FAILED
    return found if found in (proofs.HOLDS, proofs.CONSISTENT, proofs.FAILED, *DID_NOT_PASS) else ""


def cheat(library: Library, mechanism: Mechanism, session: Session, how: str, before: str = "") -> proofs.Verdict:
    """Has the verifier look at a copy in which one thing was changed, held to what the config trusts and allows.

    `before` is how the unchanged original ended, where a report holds that. Another answer that did not pass shows nothing
    when the original did not pass either, so the original is verified here when no report says how it ended. A copy whose
    proof fails shows nothing when the proof of the original failed as well, which every report says.
    """
    proven, program, terms = proofs.load(session), library.verifier(mechanism), library.terms(mechanism)
    forged = bytearray(proven.proof.read_bytes())
    forged[len(forged) // 2] ^= 1
    changed = {"answer": proofs.other_answer(proven.answer)} if how == "answer" else {"proof": bytes(forged)}
    verdict = proofs.verify(program, proven, **changed, **terms)
    if verdict.found == proofs.OTHER:  # the original is refused in the same way, so this shows nothing about the change
        raise proofs.NotVerified(f"The verifier refused the copy for its fingerprints before it looked at the change. {verdict.reason}".strip())
    if how == "answer" and verdict.found in DID_NOT_PASS and (before or proofs.verify(program, proven, **terms).found) in DID_NOT_PASS:
        raise proofs.NotVerified(f"The original did not pass either, so the result shows nothing about the change. {verdict.reason}".strip())
    if verdict.found == proofs.FAILED and before == proofs.FAILED:
        raise proofs.NotVerified(f"The proof of the original does not hold either, so the result shows nothing about the change. {verdict.reason}".strip())
    return verdict


def length_of(library: Library, session: Session | None, report: dict, target: Target) -> dict | None:
    """How many answers to each question a session like the one of a report holds, or nothing when that is not known.

    A host that was asked for a verification left its answers in a run of their own. A note read
    what came. The scale stopped the asking as soon as it had enough, so what came says little
    about how far it could have read, and a session is as long as a host is asked at most. Of the
    past sessions only one kind holds such answers, so the file of any other stays closed. For an
    authentication it counts what the buyer sent, which is less than the session holds.
    """
    run, turns, sent = (report.get("asked") or {}).get("run"), [], report.get("authentication")
    if run and target.method == SCALE:
        info = library.info(target.reference)
        return asking.wanted(info, library.questions_of(info), [SCALE], False, asking.SIZE) or None
    if run:
        turns = asking.answers_of(library.home, run)
    elif sent is not None:
        request = Authentications(library.home).load(str(sent.get("id")))
        turns = request.turns() if request else []
    elif session is not None and session.kind == PROBES and not session.error:
        turns = load_turns(session)
    return Counter(turn.question for turn in turns if turn.ok and turn.question) or None


def card(report: dict) -> dict:
    """What a verified session is known by."""
    return {"id": report["id"], "host": words.shown(report["host"]), "model": words.short_model(report["model"]), "outcome": report["outcome"],
            "at": words.when(report["at"]), "proof": any(part.get("method") == PROOF for part in report.get("mechanisms") or [])}


class Asked:
    """The questions each past session and reference holds answers to. A file is read once, the first time it matters."""

    def __init__(self):
        self._kept: dict[tuple, frozenset] = {}

    def session(self, session: Session) -> frozenset:
        key = (session.id, session.digest)
        if key not in self._kept:
            self._kept[key] = frozenset(turn.question for turn in load_turns(session) if turn.ok and turn.question)
        return self._kept[key]

    def reference(self, held: Held) -> frozenset:
        path = held.entry.questions if held.entry.adapter == "probe-runs" else held.entry.path / "questions.json"
        try:
            key = (held.id, Path(path).stat().st_mtime_ns)
            if key not in self._kept:
                tests = json.loads(Path(path).read_text(encoding="utf-8"))["tests"]
                self._kept[key] = frozenset(q["id"] for spec in tests.values() for q in spec.get("questions", []))
            return self._kept[key]
        except (OSError, TypeError, ValueError, KeyError, AttributeError):
            return frozenset()


def others(now: Now, asked: Asked, model: str, questions: set[str]) -> list[dict]:
    """Each other model that answered the reference's questions, once. Its answers come from the past session that holds
    the most, or else from its own reference. Something that shares fewer than half of the questions is left out."""
    enough, tests = lambda ids: 2 * len(ids & questions) >= len(questions), {question.split("-")[0] for question in questions}
    found: dict[str, dict] = {}

    def offer(name: str, key: str, whence: str) -> None:
        short = words.short_model(name)
        found[_model(name)] = {"key": key, "short": short, "name": f"{short} ({whence})"}

    near = [s for s in now.workspace.sessions
            if s.kind == PROBES and not s.error and s.ok and tests & set(s.tests) and _model(s.claimed_model) != _model(model)]
    for session in sorted(near, key=lambda s: (not s.with_probabilities, -s.ok)):
        try:
            if _model(session.claimed_model) not in found and enough(asked.session(session)):
                offer(session.claimed_model, f"session:{session.id}", "from a past session")
        except OSError:
            continue  # the file went away since it was read, and another session may do
    for held in now.library.references():
        if _model(held.model) not in {_model(model), *found} and enough(asked.reference(held)):
            offer(held.model, f"reference:{held.id}", "from its reference")
    return sorted(found.values(), key=lambda one: one["name"])


def copies(library: Library, reference_id: str) -> list[dict]:
    """The altered copies a reference brings, by a plain name. Only the names of their files are read here, since loading
    a reference takes seconds. Honest runs that are kept among them are no attack."""
    folder = next((h.entry.path for h in library.references() if h.id == reference_id and h.entry.adapter != "probe-runs"), None)
    names = [path.stem for path in sorted((folder / "altered").glob("*.jsonl"))] if folder else []
    names = [name for name in names if attack.kind_of(name) != attack.ELSEWHERE]
    plain = {name: COPIES.get(attack.kind_of(name)) or attack.kind_of(name).replace("-", " ").capitalize() for name in names}
    alike = Counter(plain.values())
    return [{"key": name, "short": short, "name": f"{short} ({name.partition('--')[2]})" if alike[short] > 1 else short} for name, short in plain.items()]


def answers_of(now: Now, judge: Judge, how: str, key: str) -> list[Answer]:
    """The answers that take the place of the real model's."""
    if how == "copy":
        return dict(attack.copies(judge.reference))[key]
    kind, _, name = key.partition(":")
    if kind == "reference":
        return now.library.judge(now.library.info(name), ()).reference.run.answers
    return [Answer(turn.question, turn.answer or "", turn.prompt_tokens, turn.first_token)
            for turn in load_turns(now.workspace.session(name)) if turn.ok and turn.question]


def said(how: str, short: str, share: int) -> str:
    """The attack in one short sentence."""
    return {"other": f"Every call goes to {short}", "some": f"{share}% of the calls go to {short}", "copy": f"{short} in place of the real model",
            "saved": "The host repeats a saved response"}[how]


# the picture ------------------------------------------------------------------------------
def _round(value: float) -> float:
    """The next round number away from zero."""
    if not value:
        return 0.0
    size = 10.0 ** math.floor(math.log10(abs(value)))
    return math.copysign(next(step * size for step in (1, 2, 3, 5, 10) if step * size >= abs(value) * (1 - 1e-9)), value)


class Line:
    """The line the sessions lie on. Its stops are the marks the slider can take, evenly apart on the screen."""

    def __init__(self, method: str, values: list[float], marks: list[float], compared: int):
        self.method = method
        if method == "token-count":
            counts = range(compared + 1) if compared <= 10 else [count for count in COUNTS if count < compared]
            self.stops = sorted({*counts, compared, *(int(mark) for mark in marks)})
            return
        finite, bend = [value for value in (*values, *marks) if math.isfinite(value)], BENDS[method]
        low, high = min(0.0, _round(min(finite))), _round(1.2 * max(finite))
        start, end = math.asinh(low / bend), math.asinh(high / bend)
        self.stops = sorted({*(round(bend * math.sinh(start + (end - start) * step / STEPS), 2) for step in range(STEPS + 1)), *marks})

    def stop(self, index: float) -> float:
        return round(LEFT + SPAN * index / max(1, len(self.stops) - 1), 2)

    def at(self, value: float) -> float:
        """Where a value lies, in percent. One that is past the end is drawn at the end."""
        after = min(bisect_left(self.stops, value), len(self.stops) - 1)
        if self.method == "token-count":
            return round(self.stop(after) - BESIDE, 2)
        before = max(0, after - 1)
        width = self.stops[after] - self.stops[before]
        return self.stop(before + (min(max(value, self.stops[before]), self.stops[after]) - self.stops[before]) / width if width else after)

    def shown(self, mark: float) -> str:
        return words.number(int(mark)) if self.method == "token-count" else words.distance(mark) if abs(mark) < 10 else words.number(round(mark))


def laid_out(places: list[float]) -> list[tuple[float, int]]:
    """Each dot's place and row, in the order they came. A dot takes the first row in which it touches no other, and
    moves aside where all of them are full."""
    rows, out = [[] for _ in range(ROWS)], []
    for x in places:
        spots = (x + side * step * DOT for step in range(100) for side in ((1, -1) if step else (1,)))
        spot, row = next((spot, row) for spot in spots for row, taken in enumerate(rows) if all(abs(spot - other) > DOT - 1e-6 for other in taken))
        rows[row].append(spot)
        out.append((round(spot, 2), row))
    return out


def picture(line: Line, found: attack.Found, own: float, mark: float) -> dict:
    lanes = {}
    for lane, values, wrong, side in (("honest", found.honest, lambda v: v > mark, -1), ("attacked", found.attacked, lambda v: v <= mark, 1)):
        lanes[lane] = [{"x": x, "y": MIDDLE + side * (GAP + PITCH * row), "value": min(value, 1e300), "wrong": wrong(value)}
                       for value, (x, row) in zip(values, laid_out([line.at(value) for value in values]))]
    return {**lanes, "own": line.at(own), "mark": line.stop(line.stops.index(mark)), "middle": MIDDLE, "height": HEIGHT}


def a_line(text: str) -> float:
    """The line a form names. Text that is no number comes back as no number, and the library refuses that as it refuses a
    line the scale does not have."""
    try:
        return float(text)
    except ValueError:
        return math.nan


def lines(target: Target, found: attack.Found) -> dict:
    """What each line makes of the sessions. The line in use is among them, also when it is none of the usual ones."""
    used, usual = target.mark, DEFAULT_MARKS[SCALE]
    rows = [{"line": f"{line:g}", "used": line == used, "usual": line == usual, "honest": attack.ends(found.honest, line),
             "attacked": attack.ends(found.attacked, line)} for line in sorted({*attack.LINES, used})]
    now = next(row for row in rows if row["used"])
    verdicts = {row["line"]: attack.line_verdict(row["honest"], row["attacked"]) for row in rows}
    said = (f"At {now['line']} points, {now['honest'].differs} of {len(found.honest)} honest sessions end {words.OUTCOMES['differs']} and "
            f"{now['attacked'].match} of {len(found.attacked)} attacked ones end {words.OUTCOMES['match']}.")
    return {"rows": rows, "honest": len(found.honest), "attacked": len(found.attacked), "runs": found.runs, "own_line": used != usual,
            "verdict": verdicts[now["line"]], "title": VERDICTS[verdicts[now["line"]]][0], "said": said, "allowed": attack.ALLOWED,
            "hopeless": "holds" not in verdicts.values()}


def result(target: Target, view: dict, at: int | None) -> dict:
    """The picture with the mark at one of the slider's stops, or at the mark in use when none was chosen."""
    found, method = view["found"], target.method
    usual, own = DEFAULT_MARKS[method], attack.place(SimpleNamespace(**target.part))
    line = Line(method, [*found.honest, *found.attacked, own], [usual, target.mark], target.part["detail"].get("compared", 0))
    used = line.stops.index(target.mark)
    at = used if at is None else min(at, len(line.stops) - 1)
    mark, name = line.stops[at], attack.verdict(found.honest, found.attacked, line.stops[at])
    hopeless = not attack.separable(found.honest, found.attacked)
    return {
        "picture": picture(line, found, own, mark), "left": LEFT, "span": SPAN, "at": at, "used": used, "usual_at": line.stops.index(usual),
        "stops": [[stop, line.shown(stop)] for stop in line.stops], "mark": line.shown(mark), "usual": line.shown(usual), "own_mark": target.mark != usual,
        "unit": MARKS[method], "honest": len(found.honest), "attacked": len(found.attacked), "runs": found.runs,
        "flagged": attack.flagged(found.honest, mark), "through": attack.through(found.attacked, mark), "allowed": attack.ALLOWED, "hopeless": hopeless,
        "verdict": name, "verdicts": [{"name": key, "title": title, "text": text if hopeless or not move else f"{text} {move}"}
                                      for key, (title, text, move) in VERDICTS.items()],
    }


def add(app: FastAPI, studio: Studio) -> None:
    asked = Asked()

    def offers(now: Now, found: list[Target]) -> tuple[list[dict], list[dict]]:
        """Whose answers can take the place of the real model's for the mechanisms of one report."""
        model, questions, near, seen = "", set(), {}, set()
        for target in found:
            if target.reference in seen:
                continue
            seen.add(target.reference)
            near.update({one["key"]: one for one in copies(now.library, target.reference)})
            try:
                info = now.library.info(target.reference)
                model, questions = model or info.model, questions | set(info.questions)
            except ConfigError:
                continue  # the button says what is wrong with it when it is pressed
        return others(now, asked, model, questions) if questions else [], list(near.values())

    def pick(request: Request, now: Now, mechanism: str = ""):
        """The reports to choose from. With `mechanism`, only those it measured something in, and it stays chosen."""
        shown = []
        for report in studio.reports.all():
            found = [target.mechanism.id for target in targets(report, now.library)] + [proof.id for proof in [on_proof(report, now.library)] if proof]
            if len(shown) < PICKS and found and (not mechanism or mechanism in found):
                shown.append({**card(report), "mechanism": mechanism})
        return studio.page(request, "attack.html", place="attack", title="Attack", picks=shown, report=None)

    @app.get("/attack")
    def show(request: Request, report: str = "", run: str = "", at: str = "", mechanism: str = ""):
        now, waiting = studio.taken(request)
        if waiting is not None:
            return waiting
        if not report:
            return pick(request, now, mechanism)
        loaded = studio.reports.load(report)
        if loaded is None:
            return studio.not_found(request, "report", ("/attack", "Attack"))
        found = targets(loaded, now.library)
        if not found and on_proof(loaded, now.library):
            return show_proof(request, now, loaded, run)
        if not found:
            return studio.notice(request, "This report holds nothing to attack", ["No mechanism with a line or a mark measured anything in it."],
                                 back=("/attack", "Attack"), place="attack")
        return draw(request, now, loaded, found, run, at, mechanism=mechanism)

    def draw(request: Request, now: Now, loaded: dict, found: list[Target], run: str, at: str = "", refused: str = "", mechanism: str = ""):
        """The page of one report. `refused` is what a form asked for that cannot be had, in a sentence."""
        job = studio.jobs.get(run) if run else None
        if job is not None and ((job.kind, job.about) != ("attack", loaded["id"]) or job.view["on"] not in {target.key for target in found}):
            job = None
        models, altered = offers(now, found)
        first = next((target for target in found if target.mechanism.id == mechanism), found[-1])
        view = job.view if job else {"on": first.key, "how": "other" if models else "copy" if altered else "saved", "other": "", "copy": "",
                                     "share": SHARE}
        target = next(target for target in found if target.key == view["on"])
        measured = view.get("found") or attack.Found()
        context = {"state": "ready", "result": None, "table": None, "trouble": "", "job": job, "note": target.method != SCALE,
                   "landed": len(measured.honest) + len(measured.attacked)}
        if job is not None:
            context["state"] = "running" if job.busy else job.state
            if job.state == "failed":
                context["trouble"] = words.shown(failure(job.error)[1])
            elif target.method == SCALE:  # a line is picked once every session was read
                context["table"] = None if job.busy else lines(target, measured)
            elif context["landed"]:
                context["result"] = result(target, view, None if job.busy else whole(at))
        return studio.page(
            request, "attack.html", place="attack", title="Attack", status=400 if refused else 200, picks=[], others=models, copies=altered, chosen=view,
            **context, refused=refused, report=card(loaded), targets=[{"key": one.key, "name": one.part["name"]} for one in found],
            total=2 * attack.SESSIONS)

    def show_proof(request: Request, now: Now, report: dict, run: str):
        if now.workspace.session((report.get("session") or {}).get("id") or "") is None:
            return studio.notice(request, "OIV no longer has this response", ["Its proof went with it, so nothing remains to change."],
                                 back=("/attack", "Attack"), place="attack")
        job = studio.jobs.get(run) if run else None
        if job is not None and (job.kind, job.about) != ("attack", report["id"]):
            job = None
        state = "ready" if job is None else "running" if job.busy else job.state
        return studio.page(
            request, "attack-proof.html", place="attack", title="Attack", report=card(report), cheats=CHEATS, chosen=job.view["how"] if job else "answer",
            state=state, caught=state == "done" and job.result.found in CAUGHT[job.view["how"]], said=words.shown(job.result.reason) if state == "done" else "",
            trouble=words.shown(str(job.error) if isinstance(job.error, proofs.NotVerified) else failure(job.error)[1]) if state == "failed" else "")

    def begin_proof(now: Now, report: dict, mechanism: Mechanism, how: str) -> str:
        here, session = f"/attack?report={report['id']}", now.workspace.session((report.get("session") or {}).get("id") or "")
        if session is None or how not in CHEATS:
            return here
        job = studio.jobs.start("attack", report["id"], lambda job: cheat(now.library, mechanism, session, how, ended(report, mechanism)), how=how)
        return f"{here}&run={job.id}"

    def begin(now: Now, report: dict, found: list[Target], sent) -> str:
        """Starts the attack a form asks for and returns the address of its result. A form that asks for something that is not
        there starts nothing, and gets the page's own address."""
        here, (models, altered) = f"/attack?report={report['id']}", offers(now, found)
        target, how = next((one for one in found if one.key == sent.get("on")), None), sent.get("how", "")
        source = {"other": models, "some": models, "copy": altered, "saved": [{"key": "", "short": ""}]}.get(how, [])
        key = sent.get("copy", "") if how == "copy" else "" if how == "saved" else sent.get("other", "")
        given = next((one for one in source if one["key"] == key), None)
        if target is None or given is None:
            return here
        share = min(100, max(1, whole(sent.get("share", "")) or SHARE))
        session = now.workspace.session((report.get("session") or {}).get("id") or "")

        def work(job) -> attack.Found:
            judge = now.library.judge(now.library.info(target.reference), [target.method])
            answers = None if how == "saved" else answers_of(now, judge, how, key)
            job.tell("Putting sessions together and reading them")
            measured = attack.run(judge, target.method, answers, share if how == "some" else 100, profile=length_of(now.library, session, report, target),
                                  sessions=attack.SESSIONS, stopped=job.stop.is_set, told=lambda found: job.tell(found=found))
            job.tell(found=measured)
            return measured

        job = studio.jobs.start("attack", report["id"], work, on=target.key, how=how, other=sent.get("other", ""), copy=sent.get("copy", ""), share=share,
                                said=said(how, given["short"], share), name=target.part["name"])
        return f"{here}&run={job.id}"

    @app.post("/attack")
    def press(request: Request, sent=Depends(form)):
        now, waiting = studio.taken(request)
        if waiting is not None:
            return waiting
        report = studio.reports.load(sent.get("report", ""))
        found = targets(report, now.library) if report else []
        if report and not found and (mechanism := on_proof(report, now.library)):
            return RedirectResponse(begin_proof(now, report, mechanism, sent.get("how", "")), status_code=303)
        if not found:
            return studio.not_found(request, "report", ("/attack", "Attack"))
        if sent.get("do") == "run":
            return RedirectResponse(begin(now, report, found, sent), status_code=303)
        job, at = studio.jobs.get(sent.get("run", "")), whole(sent.get("at", ""))
        target = next((one for one in found if job and one.key == job.view.get("on")), None)
        here = f"/attack?report={report['id']}"
        if target is None or job.about != report["id"] or job.state != "done" or (at is None and target.method != SCALE):
            return RedirectResponse(here, status_code=303)
        here += f"&run={job.id}"
        if sent.get("do") == "usual":
            now.library.set_mark(target.mechanism.id, target.method, None)
            return RedirectResponse(here, status_code=303)
        if target.method == SCALE and sent.get("do") == "save":
            line = a_line(sent.get("line", ""))
            try:
                now.library.set_mark(target.mechanism.id, SCALE, None if line == DEFAULT_MARKS[SCALE] else line)
            except NotALine as refused:  # the library says in a sentence which lines the scale has
                return draw(request, now, report, found, job.id, refused=str(refused))
        if target.method == SCALE:
            return RedirectResponse(here, status_code=303)
        if sent.get("do") == "save":
            stops = result(target, job.view, at)["stops"]
            mark = stops[min(at, len(stops) - 1)][0]
            now.library.set_mark(target.mechanism.id, target.method, None if mark == DEFAULT_MARKS[target.method] else mark)
            return RedirectResponse(here, status_code=303)
        return RedirectResponse(f"{here}&at={at}", status_code=303)
