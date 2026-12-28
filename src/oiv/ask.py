"""Asks one host a list of questions and writes every answer down as it arrives.

The file is a probe run as spec/probe-runs.md describes it, so whatever reads runs reads this one too. Each answer goes
out as one whole line, so a run that is stopped or breaks off keeps all it has paid for, and starting it again asks only
for what is missing.

Every connection goes through wire.py. The key is handed to it and is in nothing that is written, told or returned here.
"""
from __future__ import annotations

import json
import math
import os
import random
import threading
import time
from collections import Counter, deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Callable

from oiv import wire
from oiv.sessions.probe_runs import each_line
from oiv.wire import WireError

if TYPE_CHECKING:
    from oiv.questions import QuestionSet

AROUND = 80              # tokens a chat template is taken to put around a question
PLACES = 3               # places at the start of an answer whose token probabilities are kept
LISTED = 5               # tokens asked for at each place
WAITS = (1, 2, 4, 8)     # seconds before each further try of a question
LONGEST_WAIT = 20        # seconds a host can ask to be left alone for and be given
IN_A_ROW = 20            # questions in a row without an answer that end a run


@dataclass(frozen=True)
class Host:
    """Where the questions go. Behind a router, `tag` names the one host that may answer. It is None for a direct address."""
    base_url: str
    model: str
    tag: str | None = None
    key: str | None = field(default=None, repr=False)
    reasoning: bool = False


@dataclass(frozen=True)
class Price:
    """Dollars for one token of a prompt and for one of an answer."""
    prompt: float
    completion: float


@dataclass(frozen=True)
class Job:
    """One question to be asked once, with its request settings."""
    test: str
    question: str
    text: str
    temperature: float
    max_tokens: int


@dataclass(frozen=True)
class Estimate:
    """The most a list of questions is taken to use. The dollars are None where no price is known."""
    requests: int
    tokens_in: int
    tokens_out: int
    dollars: float | None


@dataclass(frozen=True)
class Told:
    """How far a run has come. `last` is the line just written to its file."""
    done: int
    failed: int
    total: int
    dollars: float
    last: dict


@dataclass(frozen=True)
class Summary:
    """How a run ended.

    `stopped` is empty for a run that asked everything, and else "asked", "budget", "key", "credit" or "failures". `done`
    counts the answers the file holds for the list, those of earlier runs among them. `failed`, `dollars` and `seconds` are
    of this run alone. `trouble` is for a reader, and empty where there was none. `unsure` is the most that calls of this
    run can have cost whose bill never came, which `dollars` leaves out.
    """
    done: int
    failed: int
    dollars: float
    seconds: float
    stopped: str
    trouble: str
    unsure: float = 0.0


# which questions, and what they cost ------------------------------------------------------
def jobs(questions: QuestionSet, per_question: int | dict[str, int], seed: int = 0, only: list[str] | None = None) -> list[Job]:
    """Every question as often as wanted, in an order the seed decides.

    The answers to one question are spread evenly over the run, so a run that stops early holds about as many for each.
    `per_question` is one number for all, or numbers by test or by question, where a question that is not named is not
    asked. `only` names the tests or the questions to keep.
    """
    draw, placed = random.Random(seed), []
    for test, question, text, settings in questions.questions():
        if only is not None and test not in only and question not in only:
            continue
        for name in ("temperature", "max_tokens"):
            if settings.get(name) is None:
                raise ValueError(f"{question} has no {name}, so OIV cannot send it. Give its test {test} one in the prompt file.")
        count = per_question if isinstance(per_question, int) else per_question.get(question, per_question.get(test, 0))
        job = Job(test, question, text, settings["temperature"], settings["max_tokens"])
        placed += [((number + draw.random()) / count, job) for number in range(count)]
    return [job for _, job in sorted(placed, key=lambda one: one[0])]


def _most_in(text: str) -> int:
    """The most tokens a question is taken to count as.

    That is one for every 3 plain letters or spaces, one for every byte of anything else, which is the smallest piece a
    model cuts a digit, a mark or a rare letter into, and AROUND for the chat template.
    """
    plain = sum(c.isascii() and (c.isalpha() or c == " ") for c in text)
    return math.ceil(plain / 3) + len(text.encode("utf-8", "surrogatepass")) - plain + AROUND


def estimate(jobs: list[Job], price: Price | None) -> Estimate:
    """The most a list of questions costs, with every answer at its full length.

    A few models have a chat template with a long instruction of its own, and those count more tokens for a question than
    this takes them to. A run sees that in the first answer and holds its budget by what it saw.
    """
    tokens_in, tokens_out = sum(_most_in(job.text) for job in jobs), sum(job.max_tokens for job in jobs)
    dollars = None if price is None else tokens_in * price.prompt + tokens_out * price.completion
    return Estimate(len(jobs), tokens_in, tokens_out, dollars)


def left(jobs: list[Job], path: Path) -> list[Job]:
    """The jobs a run file holds no answer for yet. A question to be asked ten times with four answers in the file has six left."""
    held = Counter(turn.question for _, _, turn, _ in each_line(Path(path)) if turn.ok) if Path(path).exists() else Counter()
    missing = []
    for job in jobs:
        if held[job.question] > 0:
            held[job.question] -= 1
        else:
            missing.append(job)
    return missing


# what is sent, and what is read from an answer --------------------------------------------
def _body(host: Host, job: Job, probabilities: bool) -> dict:
    """What is sent for one question. It is the same for every host, so that their answers can be compared."""
    body = {"model": host.model, "messages": [{"role": "user", "content": job.text}], "temperature": job.temperature, "max_tokens": job.max_tokens}
    if probabilities:
        body |= {"logprobs": True, "top_logprobs": LISTED}
    if host.tag is not None or wire.is_router(host.base_url):
        body |= {"reasoning": {"enabled": host.reasoning}, "usage": {"include": True}}
    if host.tag is not None:
        body["provider"] = {"only": [host.tag], "allow_fallbacks": False}
    return body


def _word(value) -> str | None:
    return value if isinstance(value, str) else None


def _amount(value) -> float | None:
    """A count or a cost as the host sent it, or None for what is no number from zero up."""
    return value if type(value) in (int, float) and 0 <= value < 1e15 else None


def _log(value) -> float | None:
    """A log probability as the host sent it, or None for what is no finite number."""
    return value if type(value) in (int, float) and -1e15 < value < 1e15 else None


def _inside(data, *names):
    """A value some levels down in what a host sent, or None where a level is missing or of another kind."""
    for name in names:
        data = data.get(name) if isinstance(data, dict) else None
    return data


def _text(content, depth: int = 4) -> tuple[str, str]:
    """The answer and the thoughts in a message's content, which is a text, null, or a list with parts of both kinds."""
    if isinstance(content, str):
        return content, ""
    if isinstance(content, dict) and "thinking" in content and depth:
        return "", _text(content["thinking"], depth - 1)[0]
    if isinstance(content, dict):
        return _word(content.get("text")) or "", ""
    parts = [_text(part, depth - 1) for part in content] if isinstance(content, list) and depth else []
    return "".join(text for text, _ in parts), "".join(thought for _, thought in parts)


def _thoughts(message: dict) -> str:
    """The reasoning beside an answer, under any of the names hosts give it."""
    for name in ("reasoning", "reasoning_content", "thinking"):
        if _word(message.get(name)):
            return message[name]
    details = message.get("reasoning_details")
    parts = [part for part in details if isinstance(part, dict)] if isinstance(details, list) else []
    return "".join(_word(part.get("text")) or _word(part.get("summary")) or "" for part in parts)


def _older(logprobs: dict) -> list[dict]:
    """The form of older services, which is a list of tokens with their numbers in lists beside it, in the form of today."""
    def at(name: str, place: int):
        values = logprobs.get(name)
        return values[place] if isinstance(values, list) and place < len(values) else None

    out = []
    for place, token in enumerate(logprobs["tokens"][:PLACES]):
        others = at("top_logprobs", place)
        listed = [{"token": name, "logprob": value} for name, value in others.items()] if isinstance(others, dict) else others
        out.append({"token": token, "logprob": at("token_logprobs", place), "top_logprobs": listed})
    return out


def _places(logprobs) -> list[list]:
    """The token probabilities at the start of an answer, each place as [token, log probability, [[token, log probability], ...]].

    The list ends before a place that cannot be read, so that a later place never passes for an earlier one.
    """
    places = logprobs.get("content") if isinstance(logprobs, dict) else logprobs
    if not places and isinstance(_inside(logprobs, "tokens"), list):
        places = _older(logprobs)
    out = []
    for place in places[:PLACES] if isinstance(places, list) else []:
        if not isinstance(_inside(place, "token"), str):
            break
        others = place.get("top_logprobs")
        listed = [[other["token"], other["logprob"]] for other in (others if isinstance(others, list) else [])
                  if isinstance(_inside(other, "token"), str) and _log(other.get("logprob")) is not None]
        out.append([place["token"], _log(place.get("logprob")), listed])
    return out


def _good_line(job: Job, answer: dict, asked: float, seconds: float, price: Price | None) -> dict:
    """The line for an answer. What the host left out or sent as another kind of value is null, so nothing in the file is made up."""
    choices, usage = answer.get("choices"), answer.get("usage")
    choice = choices[0] if isinstance(choices, list) and choices else None
    message = _inside(choice, "message")
    if not isinstance(message, dict) or choice.get("finish_reason") == "error":
        raise WireError("The host sent something that holds no response. Try again later.", status=200, kind="down", maybe_billed=True)
    text, thought = _text(message.get("content"))
    tokens_in, tokens_out = _amount(_inside(usage, "prompt_tokens")), _amount(_inside(usage, "completion_tokens"))
    line = {"ts": round(asked, 3), "t": job.test, "q": job.question, "status": 200, "s": round(seconds, 3), "a": text,
            "fin": _word(choice.get("finish_reason")), "pt": tokens_in, "ct": tokens_out,
            "rt": _amount(_inside(usage, "completion_tokens_details", "reasoning_tokens")), "model": _word(answer.get("model")),
            "prov": _word(answer.get("provider")), "fp": _word(answer.get("system_fingerprint")), "id": _word(answer.get("id"))}
    cost = _amount(_inside(usage, "cost"))
    if cost is None and price is not None and tokens_in is not None and tokens_out is not None:
        cost = tokens_in * price.prompt + tokens_out * price.completion
    if cost is not None:
        line["cost"] = cost
    if thought := _thoughts(message) or thought:
        line["r"] = thought
    if places := _places(choice.get("logprobs")):
        line["lp"] = places
    return line


def _bad_line(job: Job, trouble: WireError, asked: float, seconds: float) -> dict:
    """The line for a question without an answer. Its status is never 200, which would make an answer of it."""
    return {"ts": round(asked, 3), "t": job.test, "q": job.question, "status": trouble.status if trouble.status >= 300 else 0,
            "s": round(seconds, 3), "err": trouble.detail or str(trouble)}


# the file and the money -------------------------------------------------------------------
class _File:
    """A run file open for adding lines, for its owner alone. Each line goes out in one write, so none is ever mixed with another."""

    def __init__(self, path: Path):
        for folder in reversed([folder for folder in path.parents if not folder.exists()]):
            folder.mkdir(mode=0o700, exist_ok=True)
        self._file = os.open(path, os.O_RDWR | os.O_CREAT | os.O_APPEND | getattr(os, "O_BINARY", 0), 0o600)
        try:
            os.chmod(path, 0o600)
            if os.fstat(self._file).st_size:
                os.lseek(self._file, -1, os.SEEK_END)
                if os.read(self._file, 1) != b"\n":      # a last line that was cut off. It is ended, so that the next one stands on its own
                    os.write(self._file, b"\n")
        except OSError:
            self.close()
            raise

    def write(self, line: dict) -> None:
        try:
            data = (json.dumps(line, ensure_ascii=False) + "\n").encode()
        except UnicodeEncodeError:      # half of a character pair, which only its escape can carry
            data = (json.dumps(line) + "\n").encode()
        while data:
            data = data[os.write(self._file, data):]

    def close(self) -> None:
        file, self._file = self._file, -1      # a worker that comes late finds no file, and never one that was opened since
        if file >= 0:
            os.close(file)


class _Purse:
    """What a run has spent, and the most that its calls can still cost. Used under the lock of its run.

    The most starts out as the estimate has it. A host that puts more around a question, answers at greater length or bills
    a higher price than that shows it in an answer, and every later call is taken to cost that much more.
    """

    def __init__(self, budget: float | None, price: Price | None):
        self.budget, self.price = budget, price
        self.spent = 0.0            # what answers are known to have cost
        self._unsure = 0.0          # the most that calls can have cost whose bill was never seen
        self._held = 0.0            # the most that calls on their way can cost
        self._rate = price          # no lower than what the host bills for a token, as far as is known
        self._more_in, self._more_out, self._dearer = 0, 0, 1.0      # how far answers went beyond the estimate and the rate

    @property
    def blind(self) -> bool:
        """True where there is a budget to hold and nothing is known yet about the price."""
        return self.budget is not None and self._rate is None

    def hold(self, job: Job) -> float | None:
        """Sets aside the most a call can cost and gives it, or gives None where the budget has no room for it."""
        most = 0.0
        if self._rate is not None:
            tokens_in, tokens_out = _most_in(job.text) + self._more_in, job.max_tokens + self._more_out
            most = self._dearer * (tokens_in * self._rate.prompt + tokens_out * self._rate.completion)
        if self.budget is not None:
            total = self.spent + self._unsure + self._held + most
            if total > self.budget * (1 + 1e-9) or (self.blind and self.budget <= 0):
                return None
        self._held += most
        return most

    def settle(self, job: Job, held: float, line: dict, maybe_billed: bool) -> None:
        """Puts what a call cost in the place of what was held for it."""
        self._held = max(0.0, self._held - held)
        if "cost" in line:
            self.spent += line["cost"]
            self._learn(job, line["pt"] or 0, line["ct"] or 0, line["cost"])
        elif maybe_billed or line["status"] == 200:
            self._unsure += held

    def _learn(self, job: Job, tokens_in: float, tokens_out: float, cost: float) -> None:
        shown = Price(cost / max(tokens_in, 1), cost / max(tokens_out, 1))      # neither rate can be higher, since both share the bill
        self._rate = self._rate or shown
        self._more_in = max(self._more_in, tokens_in - _most_in(job.text))
        self._more_out = max(self._more_out, tokens_out - job.max_tokens)
        expected = (tokens_in or _most_in(job.text)) * self._rate.prompt + (tokens_out or job.max_tokens) * self._rate.completion
        if cost > self._dearer * expected * (1 + 1e-9):
            if expected:
                self._dearer = cost / expected
            else:
                self._rate, self._dearer = shown, 1.0


def _dollars(amount: float) -> str:
    """An amount with its cents, and with as many digits more as a small one needs."""
    whole, _, part = f"{amount:,.6f}".rstrip("0").partition(".")
    return f"${whole}.{part.ljust(2, '0')}"


def _unwritable(path: Path, error: OSError) -> str:
    return (f"OIV could not write the responses to {path} ({error.strerror or type(error).__name__}). Make room there or name another place. "
            "Then start the run again.")


# the run ----------------------------------------------------------------------------------
class _Run:
    """One run on its way. Its workers share the questions, the file and the purse, and one lock guards all three."""

    def __init__(self, host: Host, waiting: list[Job], done: int, path: Path, file: _File | None, purse: _Purse,
                 told: Callable[[Told], None] | None, stop: threading.Event | None, timeout: float):
        self.broken: BaseException | None = None      # what a listener raised, or a fault of this program
        self._host, self._url, self._timeout = host, host.base_url.rstrip("/") + "/chat/completions", timeout
        self._waiting, self._path, self._file, self._purse, self._told, self._stop = deque(waiting), path, file, purse, told, stop
        self._done, self._failed, self._total = done, 0, done + len(waiting)
        self._stopped, self._trouble, self._last = "", "", None
        self._lock, self._over = threading.Condition(), threading.Event()
        self._on_their_way = self._in_a_row = 0
        self._answered = False            # by this host in this run
        self._probabilities = True        # until the host turns out to refuse them

    def go(self, workers: int) -> None:
        """Runs the workers until every question is asked or something ends the run."""
        threads = [threading.Thread(target=self._work, name="oiv-ask", daemon=True) for _ in range(workers)]
        for thread in threads:
            thread.start()
        try:
            self._wait_for(threads)
        except BaseException:      # an interrupt from the keyboard. What is on its way will be billed, so it is waited for and kept
            self._end("asked")
            self._wait_for(threads)
            raise
        finally:
            with self._lock:
                self._file.close()

    @staticmethod
    def _wait_for(threads: list[threading.Thread]) -> None:
        for thread in threads:
            while thread.is_alive():
                thread.join(0.2)

    def _work(self) -> None:
        try:
            while (taken := self._take()) is not None:
                self._keep(*self._ask(*taken))
        except BaseException as error:
            self.broken = self.broken or error
            self._end("failures")

    def _end(self, stopped: str, trouble: str = "") -> None:
        """Ends the run. The first reason given is the one that counts."""
        with self._lock:
            if not self._over.is_set():
                self._stopped, self._trouble = stopped, trouble
                self._over.set()
            self._lock.notify_all()

    def _ended(self) -> bool:
        """True once the run is to end. This is where a stop from outside is noticed."""
        if self._stop is not None and self._stop.is_set():
            self._end("asked")
        return self._over.is_set()

    def _take(self) -> tuple[Job, float] | None:
        """The next question with the money held for it, or None once there is none to ask.

        Until a first answer has come, one question goes out at a time, so a wrong key or a wrong address costs one request.
        So it is while a budget has to be held and no answer has shown a price. Where the budget has no room, the calls on
        their way are waited for, since most of them cost less than is held for them.
        """
        with self._lock:
            while self._waiting and not self._ended():
                alone = not self._answered or self._purse.blind
                if not (alone and self._on_their_way):
                    held = self._purse.hold(self._waiting[0])
                    if held is not None:
                        self._on_their_way += 1
                        return self._waiting.popleft(), held
                    if not self._on_their_way:
                        self._end("budget")
                        break
                self._lock.wait(0.1)
        return None

    def _ask(self, job: Job, held: float) -> tuple[dict, WireError | None]:
        """Asks one question until it has an answer or has used up its tries. Gives the line to write, and why there is no answer."""
        probabilities, waits = self._probabilities, list(WAITS)
        while True:
            line, trouble = self._try(job, held, probabilities)
            if trouble is None:
                self._probabilities = self._probabilities and probabilities
                return line, None
            named, again = "logprob" in trouble.detail.lower(), self._worth_another_try(trouble)
            if probabilities and trouble.kind == "refused" and trouble.status >= 400 and (named or not self._answered):
                probabilities, wait = False, 0.0
                self._probabilities = self._probabilities and not named
            elif again and waits:
                wait = min(max(waits.pop(0) * random.uniform(1, 1.25), trouble.retry_after or 0), LONGEST_WAIT)
            elif again and probabilities and not self._answered:
                probabilities, wait = False, 0.0      # some hosts fall over a request for probabilities and never say so
            else:
                return line, trouble
            if not self._pause(wait):
                return line, trouble
            with self._lock:
                held = self._purse.hold(job)
            if held is None:
                return line, trouble

    def _try(self, job: Job, held: float, probabilities: bool) -> tuple[dict, WireError | None]:
        """One request. What it cost takes the place of what was held for it."""
        asked, started, trouble = time.time(), time.monotonic(), None
        try:
            answer, seconds = wire.post_json(self._url, _body(self._host, job, probabilities), self._host.key, self._timeout)
            line = _good_line(job, answer, asked, seconds, self._purse.price)
        except WireError as error:
            line, trouble = _bad_line(job, error, asked, time.monotonic() - started), error
        with self._lock:
            self._purse.settle(job, held, line, trouble is not None and trouble.maybe_billed)
        return line, trouble

    def _worth_another_try(self, trouble: WireError) -> bool:
        """True for a host that is busy or failing.

        One that was not reached at all is tried again only if it has answered before, so a wrong address is told at once.
        An answer that did not come in time is not asked for again, since it can have been billed.
        """
        reached = trouble.status > 0 or trouble.maybe_billed or self._answered
        return trouble.kind == "limit" or (trouble.kind == "down" and reached)

    def _pause(self, seconds: float) -> bool:
        """Waits before another try. False where the run ends before the wait does."""
        ends = time.monotonic() + seconds
        while not self._ended():
            rest = ends - time.monotonic()
            if rest <= 0:
                return True
            self._over.wait(min(rest, 0.1))
        return False

    def _keep(self, line: dict, trouble: WireError | None) -> None:
        """Writes one line, counts it and tells of it. Ends the run where the line shows that asking on is of no use."""
        with self._lock:
            self._on_their_way -= 1
            try:
                self._file.write(line)
            except OSError as error:
                self._end("failures", _unwritable(self._path, error))
                return
            if trouble is None:
                self._done, self._answered, self._in_a_row = self._done + 1, True, 0
                if self._purse.blind:
                    self._end("budget", "The host does not say what a response costs, so OIV cannot hold the budget. Give the price of the model, or "
                                        "run without a budget.")
            else:
                self._failed, self._in_a_row, self._last = self._failed + 1, self._in_a_row + 1, trouble
                self._judge(trouble)
            if self._told is not None:
                try:
                    self._told(Told(self._done, self._failed, self._total, self._purse.spent, line))
                except BaseException as error:  # the run ends in this same step, so no worker takes another question first
                    self.broken = self.broken or error
                    self._end("failures")
                    raise
            self._lock.notify_all()

    def _judge(self, trouble: WireError) -> None:
        if trouble.kind in ("key", "credit"):
            self._end(trouble.kind, str(trouble))
        elif not self._answered and (trouble.status < 400 or trouble.status in (404, 405)):
            self._end("failures", str(trouble))      # a wrong address, which every other question would meet as well
        elif self._in_a_row >= IN_A_ROW:
            self._end("failures", f"{IN_A_ROW} prompts in a row got no response, so the run stopped. {trouble}")

    def summary(self, seconds: float) -> Summary:
        trouble, many = self._trouble, self._failed != 1
        if self._stopped == "asked":
            trouble = f"The run stopped with {self._done} of {self._total} responses. Start it again to send the rest."
        elif self._stopped == "budget" and not trouble:
            trouble = (f"The next prompt could cost more than the budget of {_dollars(self._purse.budget)} has left, so the run stopped with "
                       f"{self._done} of {self._total} responses. Raise the budget to send the rest.")
        elif not self._stopped and self._failed:
            trouble = (f"{self._failed} prompt{'s' if many else ''} got no response. {self._last} Start the run again to send "
                       f"{'them' if many else 'it'} once more.")
        return Summary(self._done, self._failed, self._purse.spent, seconds, self._stopped, trouble, self._purse._unsure)


def run(host: Host, jobs: list[Job], path: Path, workers: int = 8, told: Callable[[Told], None] | None = None,
        stop: threading.Event | None = None, budget: float | None = None, price: Price | None = None, timeout: float = 120) -> Summary:
    """Asks a host a list of questions, `workers` at a time, and writes each answer to `path` as it arrives, failed ones too.

    A run can go on where an earlier one stopped. The jobs whose answers the file holds already are not asked again.

    `told` hears of every line once it is written, one at a time and in the order of the file. It is called from the run's
    own threads, so it has to be quick, and what it raises ends the run and is raised here. Setting `stop` ends the run
    once the calls on their way are back, and those are kept.

    `budget` is in dollars and for this run alone. A call goes out only where the most it can cost still fits. That most
    comes from `price`, or without one from what the first answer cost, so a host that never says what an answer costs
    needs a price. `price` also gives an answer its cost where the host states none.
    """
    started, path, missing, file = time.monotonic(), Path(path), jobs, None
    try:
        missing = left(jobs, path)
        file = _File(path) if missing else None
    except OSError as error:
        return Summary(len(jobs) - len(missing), 0, 0.0, time.monotonic() - started, "failures", _unwritable(path, error))
    course = _Run(host, missing, len(jobs) - len(missing), path, file, _Purse(budget, price), told, stop, timeout)
    if missing:
        course.go(min(max(workers, 1), len(missing)))
    if course.broken is not None:
        raise course.broken
    return course.summary(time.monotonic() - started)
