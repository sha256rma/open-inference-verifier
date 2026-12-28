"""The rules file: which mechanism runs on which answers, and how often."""
from __future__ import annotations

import hashlib
import math
import tomllib
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path

from oiv.config import ConfigError

MECHANISMS = ("token-count", "first-token", "text-audit")
TOP = ("result", "rule")
RULE_KEYS = {"name", "mechanism", "every", "window", "when"}
SPANS = ("prompt_tokens", "answer_tokens", "session_turns", "session_tokens")
WHEN_KEYS = {"tests", "probabilities", *SPANS}
RESULT_KEYS = {"label_at", "cap"}


@dataclass(frozen=True)
class Span:
    """A range with either end open. Both ends count as inside."""
    min: float | None = None
    max: float | None = None

    def holds(self, value) -> bool:
        if self.min is None and self.max is None:
            return True
        if value is None:
            return False
        return (self.min is None or value >= self.min) and (self.max is None or value <= self.max)


@dataclass(frozen=True)
class When:
    tests: tuple[str, ...] = ()
    prompt_tokens: Span = Span()
    answer_tokens: Span = Span()
    session_turns: Span = Span()
    session_tokens: Span = Span()
    probabilities: bool | None = None

    def holds(self, turn, session_turns: int, session_tokens: int) -> bool:
        if self.tests and turn.test not in self.tests:
            return False
        if self.probabilities is not None and (turn.first_token is not None) != self.probabilities:
            return False
        return (self.prompt_tokens.holds(turn.prompt_tokens) and self.answer_tokens.holds(turn.completion_tokens)
                and self.session_turns.holds(session_turns) and self.session_tokens.holds(session_tokens))


@dataclass(frozen=True)
class Rule:
    name: str
    mechanism: str
    every: int = 1
    window: int | None = None
    when: When = When()


@dataclass(frozen=True)
class RuleSet:
    rules: tuple[Rule, ...]
    label_at: float = 3.0
    cap: float = 20.0
    text: str = ""
    path: Path | None = None
    digest: str = field(default="")


def _number(value) -> bool:
    """A number as the file wrote it out, which leaves out true, false, nan and inf."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _span(rule: str, key: str, raw) -> Span:
    if not isinstance(raw, dict) or set(raw) - {"min", "max"} or not all(_number(end) for end in raw.values()):
        raise ValueError(f"In rule {rule!r}, {key} takes min and max, as in {key} = {{ min = 1, max = 9 }}")
    return Span(raw.get("min"), raw.get("max"))


def _when(rule: str, raw: dict) -> When:
    for key in raw:
        if key not in WHEN_KEYS:
            raise ValueError(f"Rule {rule!r} has an unknown condition {key!r}. The conditions are {', '.join(sorted(WHEN_KEYS))}")
    tests, probabilities = raw.get("tests", []), raw.get("probabilities")
    if not isinstance(tests, list) or not all(isinstance(test, str) for test in tests):
        raise ValueError(f'In rule {rule!r}, tests takes a list of test names, as in tests = ["t1"]. OIV found {tests!r}.')
    if probabilities is not None and not isinstance(probabilities, bool):
        raise ValueError(f"In rule {rule!r}, probabilities takes true or false. OIV found {probabilities!r}.")
    return When(
        tests=tuple(tests), probabilities=probabilities,
        **{key: _span(rule, key, raw[key]) for key in SPANS if key in raw},
    )


def _window(rule: str, raw) -> int | None:
    if raw is None or raw == "all":
        return None
    if raw == "this-prompt":
        return 1
    if isinstance(raw, int) and not isinstance(raw, bool) and raw >= 1:
        return raw
    raise ValueError(f'In rule {rule!r}, window takes "all", "this-prompt" or a number of responses. OIV found {raw!r}.')


class RulesError(ConfigError):
    """A rules file that cannot be read, does not parse or is refused. The message names the file."""


def parse_rules(text: str, path: Path | None = None) -> RuleSet:
    data = tomllib.loads(text)
    unknown = sorted(set(data) - set(TOP))
    if unknown:
        # A misspelled table would otherwise be passed over and the file would run with no rules, or with settings left at their defaults.
        raise ValueError(f"unknown name {unknown[0]!r} at the top of the file. The names there are {' and '.join(TOP)}, "
                         "written [result] and [[rule]]")
    result = data.get("result", {})
    if not isinstance(result, dict):
        raise ValueError(f"The result takes one table of settings, written [result]. OIV found {result!r}.")
    if not isinstance(data.get("rule", []), list) or not all(isinstance(raw, dict) for raw in data.get("rule", [])):
        raise ValueError("Write every rule as a table of its own, with [[rule]] and two pairs of brackets.")
    for key in result:
        if key not in RESULT_KEYS:
            raise ValueError(f"In [result], the setting {key!r} is unknown.")
        if not _number(result[key]) or result[key] <= 0:
            raise ValueError(f"In [result], {key} takes a number greater than 0. OIV found {result[key]!r}.")
    rules, names = [], set()
    for raw in data.get("rule", []):
        name = raw.get("name")
        if not name:
            raise ValueError("every rule needs a name")
        if name in names:
            raise ValueError(f"The rule name {name!r} appears twice.")
        names.add(name)
        for key in raw:
            if key not in RULE_KEYS:
                raise ValueError(f"Rule {name!r} has an unknown setting {key!r}. The settings are {', '.join(sorted(RULE_KEYS))}")
        mechanism = raw.get("mechanism")
        if mechanism not in MECHANISMS:
            raise ValueError(f"Rule {name!r} has an unknown mechanism {mechanism!r}. The mechanisms are {', '.join(MECHANISMS)}")
        every = raw.get("every", 1)
        if not isinstance(every, int) or isinstance(every, bool) or every < 1:
            raise ValueError(f"In rule {name!r}, every takes a whole number of 1 or more. OIV found {every!r}.")
        rules.append(Rule(name, mechanism, every, _window(name, raw.get("window")), _when(name, raw.get("when", {}))))
    return RuleSet(
        rules=tuple(rules), label_at=float(result.get("label_at", 3.0)), cap=float(result.get("cap", 20.0)),
        text=text, path=path, digest=hashlib.sha256(text.encode("utf-8")).hexdigest()[:12],
    )


def load_rules(path: Path | None = None) -> RuleSet:
    """Reads a rules file, or the rules that ship with the package when none is named.

    A file that cannot be read, is not TOML or is refused raises a RulesError, a kind of
    ConfigError, with one line that names the file and the problem.
    """
    if path is None:
        return parse_rules(resources.files("oiv.rules").joinpath("default.toml").read_text(encoding="utf-8"))
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as error:
        raise RulesError(f"the rules file {path} could not be read ({error.strerror or error})") from None
    except UnicodeDecodeError:
        raise RulesError(f"the rules file {path} could not be read (it is not text in UTF-8)") from None
    try:
        return parse_rules(text, Path(path))
    except tomllib.TOMLDecodeError as error:
        raise RulesError(f"the rules file {path} is not valid TOML ({error})") from None
    except ValueError as error:
        raise RulesError(f"the rules file {path} was refused. {error}") from None
