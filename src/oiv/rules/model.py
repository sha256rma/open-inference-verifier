"""The rules file: which mechanism runs on which answers, and how often."""
from __future__ import annotations

import hashlib
import tomllib
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path

MECHANISMS = ("token-count", "first-token", "text-audit")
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


def _span(rule: str, key: str, raw) -> Span:
    if not isinstance(raw, dict) or set(raw) - {"min", "max"}:
        raise ValueError(f"rule {rule!r}: {key} takes min and max, as in {key} = {{ min = 1, max = 9 }}")
    return Span(raw.get("min"), raw.get("max"))


def _when(rule: str, raw: dict) -> When:
    for key in raw:
        if key not in WHEN_KEYS:
            raise ValueError(f"rule {rule!r}: unknown condition {key!r}. Conditions are {', '.join(sorted(WHEN_KEYS))}")
    return When(
        tests=tuple(raw.get("tests", ())), probabilities=raw.get("probabilities"),
        **{key: _span(rule, key, raw[key]) for key in SPANS if key in raw},
    )


def _window(rule: str, raw) -> int | None:
    if raw is None or raw == "all":
        return None
    if raw == "this-prompt":
        return 1
    if isinstance(raw, int) and not isinstance(raw, bool) and raw >= 1:
        return raw
    raise ValueError(f'rule {rule!r}: window must be "all", "this-prompt" or a number of answers, found {raw!r}')


def parse_rules(text: str, path: Path | None = None) -> RuleSet:
    data = tomllib.loads(text)
    result = data.get("result", {})
    for key in result:
        if key not in RESULT_KEYS:
            raise ValueError(f"[result]: unknown setting {key!r}")
    rules, names = [], set()
    for raw in data.get("rule", []):
        name = raw.get("name")
        if not name:
            raise ValueError("every rule needs a name")
        if name in names:
            raise ValueError(f"the rule name {name!r} is used twice")
        names.add(name)
        for key in raw:
            if key not in RULE_KEYS:
                raise ValueError(f"rule {name!r}: unknown setting {key!r}. Settings are {', '.join(sorted(RULE_KEYS))}")
        mechanism = raw.get("mechanism")
        if mechanism not in MECHANISMS:
            raise ValueError(f"rule {name!r}: unknown mechanism {mechanism!r}. Mechanisms are {', '.join(MECHANISMS)}")
        every = raw.get("every", 1)
        if not isinstance(every, int) or isinstance(every, bool) or every < 1:
            raise ValueError(f"rule {name!r}: every must be a whole number, 1 or more, found {every!r}")
        rules.append(Rule(name, mechanism, every, _window(name, raw.get("window")), _when(name, raw.get("when", {}))))
    return RuleSet(
        rules=tuple(rules), label_at=float(result.get("label_at", 3.0)), cap=float(result.get("cap", 20.0)),
        text=text, path=path, digest=hashlib.sha256(text.encode("utf-8")).hexdigest()[:12],
    )


def load_rules(path: Path | None = None) -> RuleSet:
    """Reads a rules file, or the rules that ship with the package when none is named."""
    if path is None:
        return parse_rules(resources.files("oiv.rules").joinpath("default.toml").read_text(encoding="utf-8"))
    return parse_rules(Path(path).read_text(encoding="utf-8"), Path(path))
