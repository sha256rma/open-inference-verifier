"""Makes a reference folder out of runs of answers.

A run is a file in the format of spec/probe-runs.md, which is how the answers of a host are kept. The folder has the
shape of spec/reference.md, with the questions beside the answers, so that a host can be asked the same ones again.
"""
from __future__ import annotations

import errno
import math
import shutil
import tempfile
from collections import Counter
from pathlib import Path

from oiv.mechanisms.text_audit import MIN_ANSWERS, MIN_HALF
from oiv.questions import QuestionError, QuestionSet, load as load_questions, save as save_questions
from oiv.references import folder as folders
from oiv.references.model import Answer, Reference, Run
from oiv.references.probe_runs import DEFAULT_STATISTICS, Unloadable, read_answers

LEAST = 2 * MIN_HALF      # answers to a question below which a reference leaves the question out


class BuildError(ValueError):
    """A reference that was not built, in one or two sentences for a reader."""


# building -----------------------------------------------------------------------------------
def _taken(run: Path | list[Answer], questions: QuestionSet) -> tuple[list[Answer], dict]:
    """The answers of a run to the questions of a set, in the order they arrived, and what its file says about them."""
    try:
        answers, facts = read_answers(Path(run)) if isinstance(run, (str, Path)) else (list(run), {})
    except Unloadable as error:
        raise BuildError(f"A run of answers cannot be used. {error}.") from None
    asked = {name for _, name, _, _ in questions.questions()}
    return [answer for answer in answers if answer.question in asked], facts


def _some(count: int, of: int, what: str, why: str) -> str:
    """A sentence about something that was left out, such as "1 of 4 questions has fewer than 8 answers, so it was left out."."""
    return f"{count} of {of} {what} {'has' if count == 1 else 'have'} {why}, so {'it was' if count == 1 else 'they were'} left out."


def _only(questions: QuestionSet, names: set[str]) -> QuestionSet:
    """A set cut down to some of its questions. A test that keeps none goes as well."""
    tests = {test: {**spec, "statistics": list(spec.get("statistics") or DEFAULT_STATISTICS.get(test, [])),
                    "questions": [question for question in spec["questions"] if question["id"] in names]} for test, spec in questions.tests.items()}
    return QuestionSet(questions.name, {test: spec for test, spec in tests.items() if spec["questions"]})


def _refuse_repeats(runs: list) -> None:
    paths = [Path(run).resolve() for run in runs if isinstance(run, (str, Path))]
    for path, count in Counter(paths).items():
        if count > 1:
            raise BuildError(f"The run {path} is named twice. An honest run is a second sample of answers, so name each run once.")


def _made(questions: QuestionSet, runs: list, told: dict, about: dict) -> tuple[Reference, QuestionSet]:
    """The reference that some runs make, and the questions it holds enough answers for."""
    if not runs:
        raise BuildError("A reference needs at least one run of answers, and none was given.")
    _refuse_repeats(runs)
    answers, facts = _taken(runs[0], questions)
    counts, left_out = Counter(answer.question for answer in answers), []
    enough = {name for name, count in counts.items() if count >= LEAST}
    if not enough:
        raise BuildError(f"None of the {questions.count} questions has {LEAST} answers or more in the reference's run, so there is nothing to hold "
                         "a session against. Collect more answers to each question.")
    if len(enough) < questions.count:
        left_out.append(_some(questions.count - len(enough), questions.count, "questions", f"fewer than {LEAST} answers in the reference's run"))
    honest = []
    for run in runs[1:]:
        again = [answer for answer in _taken(run, questions)[0] if answer.question in enough]
        # A run that stopped at its start is measured on a few questions only. It swings wider than a whole one, which would
        # widen the yardstick and let more pass.
        if 2 * sum(count >= MIN_ANSWERS for count in Counter(answer.question for answer in again).values()) >= len(enough):
            honest.append(again)
    if len(honest) < len(runs) - 1:
        left_out.append(_some(len(runs) - 1 - len(honest), len(runs) - 1, "honest runs",
                              f"{MIN_ANSWERS} answers or more for fewer than half of the questions"))
    kept, width = _only(questions, enough), len(str(len(honest)))
    answers = [answer for answer in answers if answer.question in enough]
    facts = {name: value for name, value in facts.items() if name != "msat" or value}
    about["reasoning"] = about["reasoning"] or facts.get("reasoning_share", 0) > 0.5
    return Reference(
        **about, tests={test: {name: value for name, value in spec.items() if name != "questions"} for test, spec in kept.tests.items()},
        run=Run("reference", answers), honest=[Run(f"run-{number:0{width}d}", again) for number, again in enumerate(honest, 1)],
        source={**facts, **told, "answers": len(answers), **({"left_out": " ".join(left_out)} if left_out else {})},
    ), kept


def _in_the_way(into: Path) -> BuildError:
    return BuildError(f"{into} is already there, so it was left alone. Give the reference another name, or move what is there away first.")


def _put_in_place(reference: Reference, questions: QuestionSet, into: Path) -> None:
    """Writes the folder beside its place, sees that it loads, and moves it there. Whatever goes wrong, nothing is left behind."""
    made, staging = [place for place in (into.parent, *into.parent.parents) if not place.exists()], None
    try:
        into.parent.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix=".building-", dir=into.parent))
        home = staging / into.name      # one level down, so that nobody who lists the references meets a half-made one
        home.mkdir(mode=0o700)
        folders.save(reference, home)
        save_questions(questions, home / "questions.json")
        folders.load(home)
        load_questions(home / "questions.json")
        try:
            home.rename(into)      # an empty folder gives way to it
        except OSError as error:
            raise _in_the_way(into) if error.errno in (errno.EEXIST, errno.ENOTEMPTY) else error
        made = []
    finally:
        if staging is not None:
            shutil.rmtree(staging, ignore_errors=True)
        for place in made:
            try:
                place.rmdir()
            except OSError:
                break


def build(into: Path, *, id: str, label: str, kind: str, model: str, questions: QuestionSet, runs: list[Path | list[Answer]],
          reasoning: bool = False, weights: str | None = None, source: dict | None = None, same_service: list[str] = ()) -> Reference:
    """Makes the folder of a reference out of runs of answers and gives the reference back as it loads from there.

    The first run holds the reference's own answers, and the others are its honest runs. With one run only, the mechanisms
    draw their baseline from the halves of that run. A run is a file, or a list of answers as `split` gives them.

    Answers to questions outside the set are passed over. A question with too few answers in the first run is left out, as
    happens when a run stopped early, and so is an honest run that holds too little. The reference's source says so in
    `left_out`, beside what the file says about its answers and what the caller gives as `source`. A run whose answers
    report reasoning tokens makes a reasoning reference, since sessions are paired with references by those.

    The folder is made whole beside its place and then moved there. A folder that exists is never replaced, and a build that
    is refused, that fails or that is interrupted leaves nothing behind.
    """
    into = Path(into)
    try:
        if into.is_symlink() or (into.exists() and (not into.is_dir() or any(into.iterdir()))):
            raise _in_the_way(into)
        about = {"id": id, "label": label, "kind": kind, "model": model, "reasoning": reasoning, "weights": weights,
                 "same_service": list(same_service)}
        _put_in_place(*_made(questions, list(runs), dict(source or {}), about), into)
        return folders.load(into)
    except BuildError:
        raise
    except OSError as error:
        full = error.errno in (errno.ENOSPC, getattr(errno, "EDQUOT", None))
        advice = "Free some space and build it again." if full else "Choose another folder, or see that this account may write there."
        raise BuildError(f"Could not write under {into.parent} ({error.strerror or type(error).__name__}). {advice}") from None
    except (QuestionError, ValueError) as error:      # the folder does not load, for a reason its loader words
        raise BuildError(f"The reference could not be built, because {error}") from None


def split(path: Path, questions: QuestionSet, honest: int = 2, share: float = 0.5, least: int = 0) -> list[list[Answer]]:
    """One long run cut into a reference part and honest parts, for `build` to take as its runs.

    The reference part takes the first answers to each question, a `share` of them and no fewer than `least`. The honest
    parts have the rest, one stretch of the run each, so that they differ from the reference part by time as a later run
    would. Every part keeps the order in which its answers arrived. A reference keeps a question that has 8 answers or
    more in the reference part (`LEAST`), so with half of them a question needs 16.
    """
    if honest < 0:
        raise BuildError("A run cannot be cut into fewer than no honest parts.")
    answers, _ = _taken(path, questions)
    counts, seen = Counter(answer.question for answer in answers), Counter()
    parts: list[list[Answer]] = [[] for _ in range(honest + 1)]
    for answer in answers:
        count, place = counts[answer.question], seen[answer.question]
        seen[answer.question] += 1
        first = min(count, max(least, math.ceil(count * share))) if honest else count
        parts[0 if place < first else 1 + (place - first) * honest // (count - first)].append(answer)
    return parts
