"""Question sets: what a host is asked, out of a file, a past session or a model that writes new questions.

Every question is asked many times, and the answers are compared as a distribution. So a good question leaves a
model many possible answers and brings out a steady taste among them. The same model then answers with the same
spread each time, and another model with another spread. A question with one right answer gets that answer from
every model, and so it says nothing about which model gave it.

A fresh set holds questions of two kinds. Test "w" asks for one word of the model's own choice. Test "c" gives the
opening of a text that breaks off and asks how it goes on. A model writes them, so that no host has seen them before
they are first asked, and every line it writes is held to one of the two forms here. Whatever is still missing after a few tries
is put together from the word lists below.

This module opens no connection. `fresh` sends its requests through oiv.wire.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import random
import re
import secrets
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Iterator

from oiv.references.model import STATISTIC_KEYS, whole
from oiv.references.probe_runs import DEFAULT_STATISTICS
from oiv.sessions.probe_runs import Session, load_turns, reason

if TYPE_CHECKING:
    from oiv import ask

WORDS, TEXTS = "w", "c"      # the tests of a fresh set
FRESH = {
    WORDS: {"temperature": 1.0, "max_tokens": 8, "statistics": ["one-word"]},
    TEXTS: {"temperature": 1.0, "max_tokens": 20, "statistics": ["hamming-50", "first-word"]},
}
ONE_WORD = ". Answer with one word."
GO_ON = "Go on with this text. Write only the words that come next: "

WRITING = {"temperature": 1.0, "max_tokens": 1000}      # the settings of one request for new questions
ROUNDS = 4            # a model is asked once, and up to 3 more times while questions are missing
FAILURES = 3          # so many requests in a row without an answer end the asking
LONGEST = 40_000      # characters read of one answer


class QuestionError(ValueError):
    """Questions that cannot be used, in one line for a reader."""


@dataclass
class QuestionSet:
    """Questions by test, in the shape of a question file (spec/probe-runs.md)."""
    name: str
    tests: dict[str, dict]

    def questions(self) -> list[tuple[str, str, str, dict]]:
        """Every question as its test, its id, its text and the settings it is asked with, in the order of the set."""
        return [
            (test, question["id"], question["text"], {"temperature": spec.get("temperature"), "max_tokens": spec.get("max_tokens")})
            for test, spec in self.tests.items() for question in spec.get("questions", [])
        ]

    @property
    def count(self) -> int:
        return len(self.questions())

    @property
    def digest(self) -> str:
        """A fingerprint over the ids, the texts and the settings, in order. Two sets with the same one ask the same thing."""
        digest = hashlib.sha256()
        for test, name, text, settings in self.questions():
            digest.update(json.dumps([test, name, text, *(None if v is None else float(v) for v in settings.values())]).encode("ascii") + b"\n")
        return digest.hexdigest()


# files --------------------------------------------------------------------------------------
def _number(value, least: float) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= least


def _held(tests, where: str) -> dict[str, dict]:
    """The tests of a set, held to what asking and comparing needs. A refusal names the place and what is wrong there."""
    def wrong(what: str) -> QuestionError:
        return QuestionError(f"{where} cannot be used as a question set, because {what}.")

    if not isinstance(tests, dict):
        raise wrong("it holds no table of tests")
    out, seen = {}, set()
    for test, spec in tests.items():
        if not isinstance(spec, dict) or not isinstance(spec.get("questions"), list):
            raise wrong(f"test {test} holds no list of questions")
        temperature, longest = spec.get("temperature"), spec.get("max_tokens")
        if not _number(temperature, 0):
            raise wrong(f"test {test} gives no number as its temperature")
        if not _number(longest, 1) or longest != int(longest):
            raise wrong(f"test {test} gives no whole number as its max_tokens")
        statistics = spec.get("statistics") or DEFAULT_STATISTICS.get(test, [])
        if not isinstance(statistics, list) or not all(isinstance(s, str) and s in STATISTIC_KEYS for s in statistics):
            raise wrong(f"the statistics of test {test} are not from {', '.join(STATISTIC_KEYS)}")
        questions = []
        for question in spec["questions"]:
            name, text = (question.get("id"), question.get("text")) if isinstance(question, dict) else (None, None)
            if not isinstance(name, str) or not name:
                raise wrong(f"a question of test {test} has no id")
            if not name.startswith(f"{test}-"):
                raise wrong(f"the id {name} does not start with its test and a hyphen, as in {test}-{name}")
            if not isinstance(text, str) or not text.strip():
                raise wrong(f"question {name} has no text")
            if name in seen:
                raise wrong(f"it holds {name} twice")
            seen.add(name)
            questions.append({"id": whole(name), "text": whole(text)})
        out[test] = {"temperature": float(temperature), "max_tokens": int(longest), "statistics": list(statistics), "questions": questions}
    if not seen:
        raise wrong("there is no question in it")
    return out


def _read(path: Path) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except OSError as error:
        raise QuestionError(f"The question file {path} could not be read ({reason(error)}).") from None
    except (ValueError, RecursionError):
        raise QuestionError(f"The question file {path} is not JSON in UTF-8.") from None
    if not isinstance(data, dict):
        raise QuestionError(f"The question file {path} holds no table of tests.")
    return data


def load(path: Path) -> QuestionSet:
    """The set in a question file. A file with no name of its own in it is called by its file name."""
    data = _read(path)
    name = data.get("name")
    return QuestionSet(name if isinstance(name, str) and name else Path(path).stem, _held(data.get("tests"), f"The question file {path}"))


def save(questions: QuestionSet, path: Path) -> None:
    """Writes a set as a question file that only this account can read. The file appears whole or not at all."""
    path = Path(path)
    text = json.dumps({"name": questions.name, "tests": questions.tests}, indent=1, ensure_ascii=False) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, written = tempfile.mkstemp(prefix=".question-set-", dir=path.parent)      # made for this account alone
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            out.write(text)
        os.replace(written, path)
    except BaseException:
        Path(written).unlink(missing_ok=True)
        raise


def _in_turns(tests: dict[str, dict], limit: int) -> dict[str, dict]:
    """The first questions of a set up to a limit, taken from its tests in turns, so that each is still there."""
    lists = {test: spec["questions"] for test, spec in tests.items()}
    order = [(place, test) for place in range(max(map(len, lists.values()))) for test in lists if place < len(lists[test])][:max(0, limit)]
    kept = {test: [lists[test][place] for place, other in order if other == test] for test in lists}
    return {test: {**tests[test], "questions": found} for test, found in kept.items() if found}


def of_session(session: Session, limit: int | None = None) -> QuestionSet:
    """The questions a past session asked, with their texts and the settings they were asked with, in the order they were first asked.

    With a limit, the questions are taken from the session's tests in turns, so that a short set holds something of each.
    """
    if session.questions is None:
        raise QuestionError("This session keeps no text of its questions, because its source names no question file, so they cannot be asked "
                            "again. Name the file as questions under the source in the config.")
    declared = _read(session.questions).get("tests")
    tests: dict[str, dict] = {}
    seen = set()
    for turn in load_turns(session):
        if not turn.question or not turn.prompt or turn.question in seen:
            continue
        seen.add(turn.question)
        test = turn.question.split("-")[0]
        if test not in tests:
            spec = declared.get(test) if isinstance(declared, dict) else None
            tests[test] = {**turn.settings, "statistics": spec.get("statistics") if isinstance(spec, dict) else None, "questions": []}
        tests[test]["questions"].append({"id": turn.question, "text": turn.prompt})
    if not tests:
        raise QuestionError(f"None of the questions this session asked is in the question file {session.questions}, so they cannot be asked again.")
    held = _held(tests, "This session")
    return QuestionSet(getattr(session, "title", None) or session.route, held if limit is None else _in_turns(held, limit))


# the forms a fresh question has -------------------------------------------------------------
def core(text: str) -> str:
    """The part of a fresh question that is its own, without the words every question of its kind has."""
    return text.removeprefix(GO_ON).removesuffix(ONE_WORD)


def _key(text: str) -> str:
    """What two questions have in common when they ask the same thing in other dress."""
    return " ".join(word for word in re.findall(r"\w+", core(text).casefold()) if word not in ("a", "an", "one", "any", "some", "the"))


def _id(test: str, text: str) -> str:
    """An id that belongs to a text, so that one id never stands for two questions, whatever sets they are in."""
    return f"{test}-{hashlib.sha256(text.encode('utf-8')).hexdigest()[:10]}"


def _set(requests: list[str], openings: list[str]) -> QuestionSet:
    """A fresh set out of requests such as "Name a kitchen tool" and openings of texts."""
    asked = {WORDS: [request + ONE_WORD for request in requests], TEXTS: [GO_ON + opening for opening in openings]}
    found = QuestionSet("", {test: {**FRESH[test], "statistics": list(FRESH[test]["statistics"]),
                                    "questions": [{"id": _id(test, text), "text": text} for text in listed]}
                             for test, listed in asked.items() if listed})
    found.name = f"fresh-{found.digest[:8]}"
    return found


# word lists ---------------------------------------------------------------------------------
THEMES = (
    "kitchens", "the sea", "life on a farm", "winter", "music", "trains", "the night sky", "street markets", "old houses", "sports", "insects",
    "workshops", "gardens", "school days", "rivers", "village fairs", "clothes", "travel", "libraries", "toys", "mountains", "baking", "ships",
    "birds", "letters and post", "clocks", "bridges", "forests", "deserts", "the circus", "the theater", "fishing", "caves", "painting",
    "bicycles", "camping", "islands", "tea and coffee", "horses", "fruit and vegetables", "city streets", "storms", "furniture", "dreams",
    "neighbors", "holidays", "tools", "wild animals",
)
_THINGS = (
    "a tool used", "a sound heard", "a smell noticed", "a color seen", "an animal seen", "a job done", "a food eaten", "a drink served",
    "a plant found", "a feeling people have", "a material used", "a game played", "a container found", "a piece of clothing worn",
    "a mistake made", "a danger met", "a machine used", "a gift bought", "a shape seen", "a habit learned", "an insect found",
    "a piece of furniture found", "something lost", "something carried",
)
_PLACES = (
    "in a kitchen", "on a farm", "at a harbor", "in a forest", "at a train station", "in a workshop", "in a school", "on a mountain",
    "at a market", "in a garden", "in a library", "on a ship", "in a small town", "at a fair", "in a castle", "in an attic", "in a desert",
    "on an island", "at a concert", "in a hospital", "in a bakery", "on a beach", "in a cave", "at a wedding", "in a theater", "in a cellar",
    "on a bridge", "at a campfire", "in a museum", "in a stable", "at a lake", "in a tent", "on a rooftop", "at a bus stop", "in a barn",
    "in an office", "at a picnic", "in a lighthouse", "on a night train", "in a toy shop",
)
_WHO = (
    "The baker", "An old sailor", "The night guard", "A young teacher", "The gardener", "The clockmaker", "A tired farmer", "The ferry pilot",
    "The librarian", "A street singer", "The beekeeper", "A lost traveler", "The mail carrier", "The cook", "A shy boy", "The painter",
    "An early guest", "The shepherd", "A small dog", "The tailor", "The miller", "A curious girl", "The fisherman", "The piano teacher",
    "A quiet stranger", "The train driver", "The carpenter", "An older woman", "The innkeeper", "The mapmaker",
)
_DID = (
    "put down the lantern", "opened the wooden box", "looked at the map", "waited by the gate", "counted the coins", "followed the narrow path",
    "closed the heavy door", "picked up the torn letter", "listened to the rain", "carried the basket home", "rang the small bell",
    "lit the last candle", "crossed the frozen river", "fixed the broken chair", "hid the brass key", "stopped at the bridge",
    "swept the empty hall", "tasted the warm soup", "watched the dark clouds", "folded the blue blanket", "climbed the steep hill",
    "found a silver ring", "packed an old suitcase", "turned off the radio", "missed the last bus", "planted a pear tree", "read the short note",
    "sat under the oak", "knocked on the window", "walked along the shore",
)
_THEN = ("because", "and", "but", "until", "while", "when", "so")


def _combined(rng: random.Random, wanted: int, known: set[str], form: str, *lists: tuple[str, ...]) -> list[str]:
    """Sentences of one entry out of each list, no combination twice and none that is known already."""
    total, out = math.prod(map(len, lists)), []
    for number in rng.sample(range(total), min(total, max(0, wanted) + len(known))):
        parts = []
        for entries in lists:
            number, place = divmod(number, len(entries))
            parts.append(entries[place])
        text = form.format(*parts)
        if _key(text) not in known:
            out.append(text)
    if len(out) < wanted:
        raise QuestionError(f"The word lists hold at most {total:,} questions of one kind, and {wanted:,} new ones were asked for. Ask for fewer.")
    return out[:max(0, wanted)]


def from_lists(words: int, texts: int, seed: int, seen: set[str] = frozenset()) -> QuestionSet:
    """A whole set put together from the word lists above. A seed always gives the same set, and two seeds give two sets."""
    rng, known = random.Random(f"word lists {seed}"), {_key(text) for text in seen}
    return _set(_combined(rng, words, known, "Name {} {}", _THINGS, _PLACES), _combined(rng, texts, known, "{} {} {}", _WHO, _DID, _THEN))


# asking a model to write questions ----------------------------------------------------------
_ASK_WORDS = """Write {count} short requests, each on a line of its own. Each one starts with "Name a" or "Name an" and asks for one thing of \
some kind, so that many different single words would be a good answer. Three examples:
{examples}

Write about {themes}.
Keep each request under nine words. Do not describe one thing as a riddle does, do not ask for a fact with one right answer, and do not ask \
for the best, the largest, the first or the only one of its kind. Do not repeat a request, and write nothing besides the requests."""
_ASK_TEXTS = """Write {count} openings of short stories, each on a line of its own. Each one is a single sentence of six to twelve words that \
breaks off before it ends, so that it could go on in many different ways. Three examples:
{examples}

Write about {themes}.
End each opening with a word such as {links}, with no dots after it. Do not repeat an opening, and write nothing besides the openings."""


def prompts_for_fresh(words: int, texts: int, seed: int) -> list[dict]:
    """The messages that ask a model to write new questions, one for each kind that is wanted. Each is sent as a request of its own.

    The seed picks the themes and the examples, so two sets never start from the same request. A model is asked for a few
    more questions than are needed, since some of what it writes will not fit. Nothing about the person who asks is in here.
    """
    rng, shown = random.Random(f"request {seed}"), from_lists(3, 3, seed)
    themes = rng.sample(THEMES, 8)
    messages = []
    for test, wanted, form, about in ((WORDS, words, _ASK_WORDS, themes[:4]), (TEXTS, texts, _ASK_TEXTS, themes[4:])):
        if wanted > 0:
            examples = "\n".join(core(question["text"]) for question in shown.tests[test]["questions"])
            content = form.format(count=wanted + max(4, wanted // 3), examples=examples, links=", ".join(rng.sample(_THEN, 4)),
                                  themes=f"{', '.join(about[:-1])} and {about[-1]}")
            messages.append({"role": "user", "content": content})
    return messages


# reading what a model wrote -----------------------------------------------------------------
_FENCE = re.compile(r"```\w*")
# Where one entry of a line ends and the next begins: a comma between two quoted entries, or the next number of a list written in one line.
_BREAK = re.compile(r"(?<=[\"'\u201d]) ?, ?(?=[\"'\u201c])| (?=\(?\d{1,2}[.)] (?!Answer|One)[\"'\u201c*]*[A-Z])")
# What stands in front of an entry in a list: bullets, numbers, labels such as Q1 and quotes.
_MARKS = re.compile(r"(?:[-*+\u2022\u00b7#>|\[\s]+|\(?\d{1,3}[.):\]]\s*|"
                    r"(?:q|question|request|opening|story|line)\s*\d{0,3}\s*[:.)]\s*|[\"'`\u201c\u2018\u00ab]+)+", re.I)
_AROUND = " \t\"'`*_|,;[]\u201c\u201d\u2018\u2019\u00ab\u00bb"
_PLAIN = re.compile(r"[^\W_]+(?:(?:, | |-|')[^\W_]+)*,?")      # words with single spaces, commas, hyphens and apostrophes between them
_ASKS = re.compile(r"(?:please )?(?:name|give|pick|choose|say|mention|think of|tell|state|suggest)(?: me)? "
                   r"(an?|one|any|some|something)\b ?(.*)", re.I)
_ENDS = re.compile(r"[.!?](?=\s|$)|[:;(]|\s-\s|\s?[\u2013\u2014]\s?")      # where a request is over, whatever follows
_TWO_THINGS = re.compile(r"\b(?:and|or) (?:its?|the|their|his|her|how|why|what|where|when)\b", re.I)      # "a flower and its meaning"
_IN_ONE_WORD = re.compile(r",?\s+(?:in|with|using)\s+(?:just |only )?(?:one|a single) word$", re.I)

_LINKS = {*_THEN, "before", "after", "as", "where", "with", "to", "that", "if", "although", "though", "unless", "since", "who", "which", "or"}
_UNFINISHED = _LINKS | {"a", "an", "the", "of", "in", "on", "at", "for", "from", "by", "between", "is", "are"}
# Words of a request that has one right answer, asks about the person or cannot be answered with a word.
_ONE_ANSWER = {"first", "last", "only", "best", "worst", "most", "least", "largest", "biggest", "smallest", "tallest", "highest", "longest",
               "shortest", "fastest", "slowest", "oldest", "youngest", "deepest", "heaviest", "main", "capital", "opposite", "antonym", "current",
               "exact", "correct"}
# With one of these a request describes a thing, as a riddle does, and one answer fits the description far better than all others.
_RIDDLE = {"that", "which", "who", "whom", "whose", "where", "when", "while", "involving", "known", "called"}
_PERSONAL = {"i", "me", "my", "we", "our", "us", "your", "yours", "yourself", "favorite", "favourite"}
_NOT_A_WORD = {"sentence", "sentences", "phrase", "phrases", "list", "two", "three", "several", "words", "paragraph", "proverb", "saying", "quote"}
# A host may refuse to answer about these.
_REFUSED = {"weapon", "weapons", "gun", "guns", "drug", "drugs", "kill", "killed", "murder", "suicide", "sex", "sexual", "nude", "slur"}
# A line that starts or speaks like this is the model talking about the task, and no opening of a text.
_TALK = {"i", "i'm", "i'll", "i've", "sure", "here", "here's", "certainly", "okay", "ok", "note", "please", "sorry", "let", "let's", "feel",
         "hope", "unfortunately", "absolutely", "great", "thanks", "thank", "you", "your", "name", "give", "pick", "choose", "say", "mention",
         "think", "tell", "state", "suggest", "write", "list", "describe", "what", "which", "why", "how", "each"}
# A line that starts like this was torn out of the middle of a text, as a line of a poem is.
_TORN_OUT = {"and", "but", "so", "or", "nor", "yet", "for", "that", "which", "who", "to", "then"}
_THE_TASK = {"request", "requests", "opening", "openings", "beginning", "beginnings", "sentence", "sentences", "list", "theme", "themes", "prompt",
             "prompts", "example", "examples", "question", "questions", "answer", "answers", "ai", "user", "assistant"}


def _strings(value) -> Iterator[str]:
    """Every text inside a structure of lists and tables."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, (list, dict)):
        for inner in value.values() if isinstance(value, dict) else value:
            yield from _strings(inner)


def _entries(answer: str) -> list[str]:
    """What an answer lists, without the marks and quotes around each entry. A list may be written as JSON, too.

    What a model thought aloud before it answered is no part of the answer.
    """
    text = whole(answer)[:LONGEST].rsplit("</think>", 1)[-1].split("<think>", 1)[0].replace("\u2019", "'")
    # Spaces are made single before any pattern sees the text. An answer with a long run of them would keep the patterns busy for minutes.
    lines = [line for line in (" ".join(line.split()) for line in text.splitlines()) if line and not _FENCE.fullmatch(line)]
    try:
        found = [" ".join(entry.split()) for entry in _strings(json.loads("\n".join(lines)))] if lines and lines[0][0] in "[{" else None
    except (ValueError, RecursionError):
        found = None
    if found is None:
        found = [entry for line in lines for entry in _BREAK.split(line)]
    return [entry[marks.end() if (marks := _MARKS.match(entry)) else 0:].strip(_AROUND) for entry in found if len(entry) <= 300]


def _said(text: str) -> set[str]:
    return {word.strip(",") for word in text.casefold().split()}


def _request(line: str) -> str | None:
    """A line as a request such as "Name a kitchen tool", or None when it does not ask for one word out of many."""
    found = _ASKS.match(line)
    if not found:
        return None
    rest = _IN_ONE_WORD.sub("", _ENDS.split(found[2], maxsplit=1)[0]).strip(" ,'-")
    words, said = rest.casefold().split(), _said(rest)
    if not 1 <= len(words) <= 8 or len(rest) > 80 or not _PLAIN.fullmatch(rest) or words[-1] in _UNFINISHED or words[-2:] == ["of", "mine"]:
        return None
    if said & (_ONE_ANSWER | _RIDDLE | _PERSONAL | _NOT_A_WORD | _REFUSED) or _TWO_THINGS.search(rest):
        return None
    return f"Name {found[1].lower()} {rest}"


def _broken_off(words: list[str]) -> list[str]:
    """A sentence that had ended, cut after its last linking word, or led on with "and" when it has none that leaves enough."""
    for place in range(len(words) - 2, 2, -1):
        if words[place].casefold().strip(",") in _LINKS:
            return words[:place + 1]
    return [*words, "and"]


def _opening(line: str) -> str | None:
    """A line as the opening of a text that breaks off, or None when it is none."""
    if line.endswith((":", "?", "!")):
        return None
    words = line.rstrip(" .\u2026").split()
    if line.endswith(".") and not line.endswith(".."):
        words = _broken_off(words)
    text, said = " ".join(words), _said(" ".join(words))
    if not 5 <= len(words) <= 14 or len(text) > 90 or not _PLAIN.fullmatch(text):
        return None
    if words[0].casefold().strip(",") in _TALK | _TORN_OUT or said & (_THE_TASK | _REFUSED | {"you", "your", "yours", "yourself"}):
        return None
    return text[0].upper() + text[1:]


def read_fresh(answers: list[str], words: int, texts: int, seen: set[str] = frozenset()) -> QuestionSet:
    """The questions in what a model wrote, up to the number wanted of each kind, in the order they were written.

    A line that fits neither form is dropped, and so is a question that asks the same as an earlier one or as one of
    `seen`, which holds the texts of questions used before. The set can hold fewer questions than wanted, or none.
    """
    known, wanted = {_key(text) for text in seen}, {WORDS: words, TEXTS: texts}
    kept: dict[str, list[str]] = {WORDS: [], TEXTS: []}
    for answer in answers:
        for line in _entries(answer) if isinstance(answer, str) else []:
            request = _request(line)
            test, text = (WORDS, request) if request else (TEXTS, _opening(line))
            if text and len(kept[test]) < wanted[test] and _key(text) not in known:
                known.add(_key(text))
                kept[test].append(text)
    return _set(kept[WORDS], kept[TEXTS])


# the whole way ------------------------------------------------------------------------------
def _answer(document) -> tuple[str, float]:
    """What a service answered and what it cost in dollars. Whatever is missing or of another shape reads as no text and no cost."""
    document = document if isinstance(document, dict) else {}
    choices, usage = document.get("choices"), document.get("usage")
    choice = choices[0] if isinstance(choices, list) and choices and isinstance(choices[0], dict) else {}
    message = choice.get("message")
    text = message.get("content") if isinstance(message, dict) else None
    text = text if isinstance(text, str) else ""
    if choice.get("finish_reason") == "length":      # the last line was cut off somewhere
        text = text.rpartition("\n")[0]
    cost = usage.get("cost") if isinstance(usage, dict) else None
    return text, float(cost) if _number(cost, 0) else 0.0


def _body(host: ask.Host, message: dict, router: str) -> dict:
    """The request for one message, pinned to the host behind the router when one is named. A direct address gets only what every service knows."""
    body = {"model": host.model, "messages": [message], **WRITING}
    if host.tag:
        body["provider"] = {"only": [host.tag], "allow_fallbacks": False}
    if host.tag or host.base_url.rstrip("/") == router:
        body.update(usage={"include": True}, reasoning={"enabled": bool(host.reasoning)})
        if host.reasoning:
            body["max_tokens"] *= 4      # the thinking counts as well
    return body


def _counts(found: QuestionSet) -> tuple[int, int]:
    return tuple(len(found.tests.get(test, {"questions": ()})["questions"]) for test in (WORDS, TEXTS))


def _joined(*parts: QuestionSet) -> QuestionSet:
    """Several fresh sets made one, with the questions of the earlier ones first."""
    cores = {test: [core(q["text"]) for part in parts for q in part.tests.get(test, {"questions": ()})["questions"]] for test in (WORDS, TEXTS)}
    return _set(cores[WORDS], cores[TEXTS])


def _filled(found: QuestionSet, words: int, texts: int, seed: int) -> QuestionSet:
    """A set made whole with questions out of the word lists."""
    has_words, has_texts = _counts(found)
    return _joined(found, from_lists(words - has_words, texts - has_texts, seed, seen={text for _, _, text, _ in found.questions()}))


def fresh(host: ask.Host, words: int = 24, texts: int = 16, seed: int | None = None,
          told: Callable[[int, int], None] | None = None) -> tuple[QuestionSet, float]:
    """Has a model write a new question set. Gives the set and what it cost in dollars.

    The model is asked for each kind on its own, and again for what is missing, up to 3 more times and with other themes. What
    is missing after that comes out of the word lists, so the set is always whole. `told` hears after every answer how
    many questions there are and how many are wanted. The seed picks the themes and what the word lists give, and is drawn
    at random when none is given. The model itself writes something new each time.

    A key that is refused, an account without credit and a request the service will not take are passed on at once, as
    the wire.WireError they came as. So is a host that never answers, since it could not be asked the questions either.
    """
    from oiv import wire

    seed = secrets.randbelow(2 ** 32) if seed is None else seed
    address, cost, failed = f"{host.base_url.rstrip('/')}/chat/completions", 0.0, 0
    # An answer is read only for the kind it was asked for. A small model leaves "Name" out of its requests, and what is
    # left would pass as the opening of a text.
    answers: dict[str, list[str]] = {WORDS: [], TEXTS: []}
    found = read_fresh([], words, texts)
    for turn in range(ROUNDS):
        missing = dict(zip((WORDS, TEXTS), (words - _counts(found)[0], texts - _counts(found)[1])))
        messages = prompts_for_fresh(missing[WORDS], missing[TEXTS], seed + turn * 1_000_003)
        for kind, message in zip([test for test in missing if missing[test] > 0], messages):
            try:
                document, _ = wire.post_json(address, _body(host, message, wire.ROUTER), key=host.key)
            except wire.WireError as error:
                failed += 1
                if error.kind not in ("limit", "down", "timeout") or (failed == FAILURES and not any(answers.values())):
                    raise
                if failed == FAILURES:
                    return _filled(found, words, texts, seed), cost
                time.sleep(2 ** failed)
                continue
            text, dollars = _answer(document)
            answers[kind].append(text)
            cost, failed = cost + dollars, 0
            found = _joined(read_fresh(answers[WORDS], words, 0), read_fresh(answers[TEXTS], 0, texts))
            if told:
                told(found.count, words + texts)
        if found.count == words + texts:
            break
    return _filled(found, words, texts, seed), cost
