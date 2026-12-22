"""Holds this program's scores against score files an earlier scoring run left behind.

The mechanisms here were written to follow an audit that had already been scored. This
module scores the same sessions again, with the same fixed sample sizes, and lists every
difference. It is how a change to a mechanism is shown not to have moved any result.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from oiv.config import Config
from oiv.mechanisms.first_token import FirstToken
from oiv.mechanisms.text_audit import MARK, TextAudit
from oiv.mechanisms.token_count import TokenCount
from oiv.pipeline import load_reference
from oiv.references.probe_runs import read_answers

SHOWN = 5e-5


@dataclass
class Row:
    tag: str
    route: str
    stored: float
    found: float
    stored_call: bool
    found_call: bool

    @property
    def difference(self) -> float:
        return self.found - self.stored


@dataclass
class Section:
    name: str
    rows: list[Row] = field(default_factory=list)

    @property
    def compared(self) -> int:
        return len(self.rows)

    @property
    def calls_agree(self) -> int:
        return sum(1 for r in self.rows if r.stored_call == r.found_call)

    @property
    def largest(self) -> float:
        return max((abs(r.difference) for r in self.rows), default=0.0)


@dataclass
class Report:
    sections: list[Section] = field(default_factory=list)
    constants: list[tuple[str, float, float]] = field(default_factory=list)
    missing: list[tuple[str, str]] = field(default_factory=list)

    @property
    def agrees(self) -> bool:
        return bool(self.sections) and not self.missing and all(s.calls_agree == s.compared for s in self.sections)


def _by_question(answers, pick):
    out: dict[str, list] = {}
    for a in answers:
        value = pick(a)
        if value is not None:
            out.setdefault(a.question, []).append(value)
    return out


def validate(config: Config) -> Report:
    report = Report()
    for entry in config.validations:
        reference = load_reference(next(r for r in config.references if r.id == entry.reference))
        source = next(s for s in config.sources if s.name == entry.source)
        text, first, count = TextAudit(reference), FirstToken(reference), TokenCount(reference)
        profile = {q: entry.answers.get(q.split("-")[0], 0) for q in reference.run.texts()}
        loaded: dict[tuple[str, str], list | None] = {}

        def answers(tag: str, route: str):
            key = (tag, route)
            if key not in loaded:
                path = Path(source.runs) / tag / f"{route}.jsonl"
                loaded[key] = read_answers(path)[0] if path.exists() else None
                if loaded[key] is None and key not in report.missing:
                    report.missing.append(key)
            return loaded[key]

        if entry.text_audit:
            stored = json.loads(Path(entry.text_audit).read_text(encoding="utf-8"))
            mark = stored.get("margin", MARK)
            mean, spread, _ = text.moments("halves", profile)
            for key in mean:
                report.constants.append((f"text audit baseline mean, {key}", stored["baseline"]["mean"][key], mean[key]))
                report.constants.append((f"text audit baseline spread, {key}", stored["baseline"]["sd"][key], spread[key]))
            as_ran, counts = Section("Text audit, baseline as it ran"), Section("Prompt token counts")
            for audit in stored["audits"]:
                found = answers(audit["tag"], audit["path"])
                if found is None:
                    continue
                reading = text.score(_by_question(found, lambda a: a.text), baseline="halves", profile=profile)
                as_ran.rows.append(Row(audit["tag"], audit["path"], audit["score"], reading.value, bool(audit["flag"]), reading.value > mark))
                if "prompt_token_mismatch_questions" in audit:
                    differing = count.score(_by_question(found, lambda a: a.prompt_tokens)).value or 0
                    was = audit["prompt_token_mismatch_questions"]
                    counts.rows.append(Row(audit["tag"], audit["path"], was, differing, was > 0, differing > 0))
            report.sections.append(as_ran)
            if counts.rows:
                report.sections.append(counts)
        if entry.text_audit_honest:
            section = Section("Text audit, honest-run baseline")
            for audit in json.loads(Path(entry.text_audit_honest).read_text(encoding="utf-8")):
                found = answers(audit["tag"], audit["path"])
                if found is None:
                    continue
                reading = text.score(_by_question(found, lambda a: a.text), baseline="honest", profile=profile)
                section.rows.append(Row(audit["tag"], audit["path"], audit["score"], reading.value, audit["score"] > MARK, reading.value > MARK))
            report.sections.append(section)
        if entry.first_token:
            stored = json.loads(Path(entry.first_token).read_text(encoding="utf-8"))
            lists = lambda found: _by_question(found, lambda a: a.first_token)
            honest = [first.score(lists(run.answers)).value for run in reference.honest]
            threshold = 3 * max(first.half_baseline + [h for h in honest if h is not None])
            for i, (was, now) in enumerate(zip(stored.get("baseline_halves", []), first.half_baseline)):
                report.constants.append((f"first-token half split {i + 1}", was, now))
            report.constants.append(("first-token mark", stored["threshold"], threshold))
            section = Section("First-token probabilities")
            for row in stored["rows"]:
                found = answers(row["tag"], row["path"])
                if found is None:
                    continue
                value = first.score(lists(found)).value
                section.rows.append(Row(row["tag"], row["path"], row["all"], value, row["all"] > stored["threshold"], value > threshold))
            report.sections.append(section)
    order = ["Text audit, baseline as it ran", "Text audit, honest-run baseline", "First-token probabilities", "Prompt token counts"]
    report.sections.sort(key=lambda s: order.index(s.name))
    return report


def render(report: Report, every_row: bool = False) -> str:
    """The report as text. Rows that differ are always listed, and all rows when asked."""
    if not report.sections:
        return "No stored scores to compare with. Add a [[validation]] section to the config file.\n"
    lines = []
    for section in report.sections:
        lines.append(f"{section.name}: {section.calls_agree} of {section.compared} calls agree, largest difference {section.largest:.4g}")
        shown = [r for r in section.rows if every_row or abs(r.difference) >= SHOWN or r.stored_call != r.found_call]
        for r in sorted(shown, key=lambda r: -abs(r.difference)):
            call = "" if r.stored_call == r.found_call else f"  call was {'differs' if r.stored_call else 'match'}, now {'differs' if r.found_call else 'match'}"
            lines.append(f"  {r.tag:10s} {r.route:44s} stored {r.stored:12.6f}  found {r.found:12.6f}  difference {r.difference:+.6f}{call}")
        hidden = section.compared - len(shown)
        if hidden:
            lines.append(f"  {hidden} more differ by less than {SHOWN}")
    if report.constants:
        worst = max(report.constants, key=lambda c: abs(c[2] - c[1]))
        lines.append(f"Baseline numbers: {len(report.constants)} compared, largest difference {abs(worst[2] - worst[1]):.3g} ({worst[0]})")
    for tag, route in report.missing:
        lines.append(f"Stored session with no file: {tag}/{route}")
    lines.append("Every call agrees with the stored scores." if report.agrees else "Some calls or files do not agree with the stored scores.")
    return "\n".join(lines) + "\n"
