"""The docs are held to the code. Examples in them have to load, and names in them have to exist."""
import argparse
import hashlib
import inspect
import json
import math
import re
import runpy
import tomllib
from collections import Counter
from dataclasses import fields as fields_of
from pathlib import Path
from types import SimpleNamespace

import pytest

from conftest import line, write_jsonl
from helpers import WIDE, Source as Sampler, make_reference, turns, wide_reference
from oiv import ask, asking, attack, authentication, cli, config as settings, evidence, fetch, gate, guide, home, library, pipeline, programs, reports, together, verify, verifying
from oiv.config import DEFAULT_PORT, Config, Source, load_config
from oiv.evidence import Evidence, Rule
from oiv.mechanisms import first_token, samples, text_audit, token_count
from oiv.references import folder
from oiv.references.model import KINDS, STATISTIC_KEYS, Answer
from oiv.rules.model import MECHANISMS, RESULT_KEYS, RULE_KEYS, WHEN_KEYS, load_rules, parse_rules
from oiv.score import calibrate, decibans, result as score_result, wording
from oiv.sessions import probe_runs, proofs, proxy_db
from oiv.sessions.probe_runs import discover, load_turns
from oiv.verify import DEFAULT_MARKS, MANY_ANSWERS, MANY_HELD, METHODS, NOTES, SCALE, Judge, Result
from oiv.studio import chart, words as studio_words
from oiv.studio.core import ADMIN
from oiv.studio.pages import reports as reports_page
from oiv.studio.records import LABELS
from test_authentication import MESSAGES, message_session
from test_programs import STEADY, made, run as run_program

ROOT = Path(__file__).resolve().parents[1]
DOCS = ["README.md", "spec/evidence.md", "spec/results.md", "spec/threats.md", "spec/reference.md", "spec/proofs.md", "spec/live.md",
        "spec/authentication.md", "spec/samples.md", "spec/probe-runs.md", "spec/rules.md", "spec/reading.md"]
PATH_KEYS = {"runs", "questions", "routes", "proxy_db", "path", "reference_run", "honest_runs", "rules", "cache", "data", "database", "verifier",
             "text_audit", "text_audit_honest", "first_token", "token_file", "files"}
SERVICE = "References from a reference service"


def doc(name: str) -> str:
    path = ROOT / name
    assert path.exists(), f"{name} is not written yet"
    return path.read_text(encoding="utf-8")


def fenced(text: str, language: str = r"\w*") -> list[str]:
    """The fenced code blocks of a doc, all of them or those of one language."""
    return re.findall(rf"^```{language}\n(.*?)^```", text, flags=re.S | re.M)


def without_blocks(text: str) -> str:
    return re.sub(r"^```.*?^```", "", text, flags=re.S | re.M)


def part(text: str, heading: str) -> str:
    """One section of a doc, from its heading to the next heading of the same level or a higher one."""
    kept, level, in_block = [], 0, False
    for line in text.splitlines():
        in_block = in_block != line.startswith("```")
        mark = None if in_block else re.match(r"(#+) (.+)", line)
        if mark and level and len(mark.group(1)) <= level:
            break
        if mark and not level and mark.group(2).strip() == heading:
            level = len(mark.group(1))
        if level:
            kept.append(line)
    assert kept, f"no section named {heading}"
    return "\n".join(kept) + "\n"


def table(text: str, first: str) -> dict[str, list[str]]:
    """The rows of the table whose first column is headed `first`. Each row is known by its first cell, without backticks."""
    rows, inside = {}, False
    for line in text.splitlines():
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")] if line.lstrip().startswith("|") else None
        if cells is None:
            inside = False
        elif cells[0] == first:
            inside = True
        elif inside and not set(line) <= set("|-: "):
            rows[cells[0].strip("`")] = cells[1:]
    assert rows, f"no table headed {first}"
    return rows


def flat(text: str) -> str:
    """A doc as one line, so that a sentence is found wherever its lines break."""
    return " ".join(text.split())


def named_files(text: str) -> dict[str, str]:
    """Example files a doc shows: a heading that is a file name in backticks, then the next fenced block."""
    found, name, inside, lines = {}, None, False, []
    for line in text.splitlines():
        if inside:
            if line.startswith("```"):
                found[name], name, inside = "\n".join(lines) + "\n", None, False
            else:
                lines.append(line)
        elif line.startswith("#"):
            heading = re.fullmatch(r"#+ `([^`]+)`", line.strip())
            name = heading.group(1) if heading else None
        elif line.startswith("```") and name:
            inside, lines = True, []
    return found


def write_files(root: Path, files: dict[str, str]) -> None:
    for name, content in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(content, encoding="utf-8")


# the example config -----------------------------------------------------------------------
def made_up(path: str) -> bool:
    return path.startswith(("~/", "/path/to/"))


def paths_in(data) -> list[str]:
    found = []
    if isinstance(data, dict):
        for key, value in data.items():
            if key in PATH_KEYS and isinstance(value, str):
                found.append(value)
            elif key in PATH_KEYS and isinstance(value, list):
                found += [v for v in value if isinstance(v, str)]
            else:
                found += paths_in(value)
    elif isinstance(data, list):
        for item in data:
            found += paths_in(item)
    return found


def switched_on(text: str) -> str:
    """The example with its optional settings on. An optional setting starts with # and no space."""
    return "\n".join(line[1:] if re.match(r"#[^\s#]", line) else line for line in text.splitlines()) + "\n"


def test_the_example_config_reads_opencode_and_nothing_else_until_a_setting_is_switched_on():
    text = doc("config.example.toml")
    config = load_config(ROOT / "config.example.toml")
    assert [source.adapter for source in config.sources] == ["opencode"] and not config.references and config.port == DEFAULT_PORT
    assert not paths_in(tomllib.loads(text)), "a path that is made up could not be read"


def test_the_example_config_loads_with_every_optional_setting_switched_on(tmp_path):
    text = doc("config.example.toml")
    full = switched_on(text)
    assert full != text
    (tmp_path / "config.toml").write_text(full, encoding="utf-8")
    config = load_config(tmp_path / "config.toml")
    paths = paths_in(tomllib.loads(full))
    assert len(paths) >= 10 and all(made_up(p) for p in paths), paths
    assert config.rules is not None and config.port == DEFAULT_PORT and config.validations and config.service_name
    assert {s.adapter for s in config.sources} == set(settings.ADAPTERS["source"])
    assert {r.kind for r in config.references} == {"maker-api", "own-gpu"}
    assert all(r.weights for r in config.references if r.kind == "own-gpu")
    assert {r.adapter for r in config.references} == {"probe-runs", "folder"}
    assert {v.reference for v in config.validations} <= {r.id for r in config.references}
    assert {v.source for v in config.validations} <= {s.name for s in config.sources}
    assert any(s.proxy_db and s.routes and s.settings for s in config.sources)
    assert all(made_up(program.run[0]) for program in config.programs) and [program.gives for program in config.programs] == ["decides"]


def test_the_example_config_names_a_made_up_service_as_an_optional_setting(tmp_path):
    text = doc("config.example.toml")
    assert load_config(ROOT / "config.example.toml").service_url is None
    (tmp_path / "config.toml").write_text(switched_on(text), encoding="utf-8")
    config = load_config(tmp_path / "config.toml")
    secure, host, _, _ = fetch._address(config.service_url)
    assert secure and host.endswith(".example") and config.service_token_file
    assert made_up(tomllib.loads(switched_on(text))["service"]["token_file"])


# the readme -------------------------------------------------------------------------------
def commands() -> dict[str, set[str]]:
    parser = cli.build_parser()
    choices = next(a.choices for a in parser._actions if isinstance(a, argparse._SubParsersAction))
    return {name: set(sub._option_string_actions) - {"-h", "--help"} for name, sub in choices.items()}


def shown_commands(text: str) -> list[tuple[str, set[str], str]]:
    lines = [line for block in fenced(text) for line in block.splitlines()]
    lines += re.findall(r"`([^`\n]+)`", without_blocks(text))
    found = []
    for line in lines:
        match = re.search(r"(?:^|\s)oiv ([a-z][\w-]*)(.*)", line)
        if match:
            found.append((match.group(1), set(re.findall(r"(?<!\S)(--[\w-]+)", match.group(2))), line))
    return found


def test_every_command_and_flag_the_readme_shows_exists():
    known = commands()
    shown = shown_commands(doc("README.md"))
    for command, flags, line in shown:
        assert command in known, line
        assert flags <= known[command], line
    assert {command for command, _, _ in shown} == set(known)


def test_the_readme_shows_every_flag_the_command_has():
    shown: dict[str, set[str]] = {}
    for command, flags, _ in shown_commands(doc("README.md")):
        shown.setdefault(command, set()).update(flags)
    assert shown == commands()


def test_the_readme_says_what_fetch_changes_about_privacy_and_about_what_is_built():
    text = doc("README.md")
    assert "`oiv fetch`" in part(text, "Privacy")
    assert "Fetching references from a service." not in part(text, "What is not built yet")


def test_the_rules_example_in_the_readme_parses():
    examples = [block for block in fenced(doc("README.md"), "toml") if "[[rule]]" in block]
    assert examples and all(parse_rules(block).rules for block in examples)


def test_files_the_docs_point_at_exist():
    for name in DOCS:
        text = doc(name)
        targets = re.findall(r"\]\(([^)#]+)(?:#[^)]*)?\)", without_blocks(text))
        targets += [s for s in re.findall(r"`([^`\n]+)`", without_blocks(text))
                    if re.fullmatch(r"(?:spec|src|tests)/[\w./-]+|[\w.-]+\.(?:md|toml)", s)]
        for target in targets:
            if target.startswith("https://arxiv.org/abs/"):  # a paper may be named with its address, and nothing else outside
                continue
            assert not target.startswith("http"), (name, target)
            here = (ROOT / name).parent / target
            assert here.exists() or (ROOT / target).exists(), (name, target)


def test_the_readme_names_the_licenses_of_the_code_and_the_fonts():
    text = doc("README.md")
    assert "MIT" in text and "SIL Open Font License" in text and "src/oiv/studio/static/fonts" in text
    assert (ROOT / "LICENSE").exists() and list((ROOT / "src/oiv/studio/static/fonts").glob("OFL*.txt"))


# the rules file ---------------------------------------------------------------------------
def test_every_rules_example_in_the_spec_parses():
    examples = fenced(doc("spec/rules.md"), "toml")
    assert len(examples) >= 3
    for example in examples:
        assert parse_rules(example).rules, example


def test_the_rules_spec_names_every_setting_condition_and_mechanism():
    text = doc("spec/rules.md")
    for name in sorted(RULE_KEYS | WHEN_KEYS | RESULT_KEYS | set(MECHANISMS)):
        assert f"`{name}`" in text, name
    for value in ('"all"', '"this-prompt"'):
        assert value in text, value


def test_the_rules_examples_use_every_setting_condition_and_mechanism_between_them():
    rules, conditions, results, mechanisms = set(), set(), set(), set()
    for example in fenced(doc("spec/rules.md"), "toml"):
        data = tomllib.loads(example)
        results |= set(data.get("result", {}))
        for rule in data.get("rule", []):
            rules |= set(rule)
            conditions |= set(rule.get("when", {}))
            mechanisms.add(rule["mechanism"])
    assert (rules, conditions, results, mechanisms) == (RULE_KEYS, WHEN_KEYS, RESULT_KEYS, set(MECHANISMS))


def test_the_rules_spec_shows_the_rules_that_ship():
    shown = parse_rules(named_files(doc("spec/rules.md"))["src/oiv/rules/default.toml"])
    shipped = load_rules()
    assert (shown.rules, shown.label_at, shown.cap) == (shipped.rules, shipped.label_at, shipped.cap)


# probe-run files --------------------------------------------------------------------------
def test_the_probe_run_spec_names_every_stored_field():
    text = doc("spec/probe-runs.md")
    for key in LABELS:
        assert f"`{key}`" in text, key


def test_the_probe_run_spec_names_every_table_and_column_read_from_the_proxy_database():
    text = doc("spec/probe-runs.md")
    assert len(proxy_db._WANTED) == 4
    for table, columns in proxy_db._WANTED.items():
        assert f"`{table}`" in text, table
        for column in columns:
            assert f"`{column}`" in text, (table, column)


def test_the_example_files_in_the_probe_run_spec_are_read_as_a_session(tmp_path):
    files = named_files(doc("spec/probe-runs.md"))
    runs = [name for name in files if name.endswith(".jsonl")]
    assert len(runs) == 1 and {"questions.json", "routes.json"} <= set(files)
    write_files(tmp_path, files)
    source = Source(name="past", runs=tmp_path / Path(runs[0]).parts[0], questions=tmp_path / "questions.json",
                    routes=tmp_path / "routes.json")
    (session,) = discover(source)
    assert (session.tag, session.route) == (Path(runs[0]).parts[1], Path(runs[0]).stem)
    assert session.turns >= 2 and session.ok >= 1 and session.failed >= 1 and session.route_info
    turns = load_turns(session)
    answered = next(t for t in turns if t.ok)
    assert answered.prompt and answered.settings and answered.first_token and answered.provider and answered.response_id
    failed = next(t for t in turns if not t.ok)
    assert failed.error and failed.status != 200
    stored = {key for line in files[runs[0]].splitlines() for key in json.loads(line)}
    assert stored == set(LABELS) - {"cost"}


# references -------------------------------------------------------------------------------
def test_the_example_reference_in_the_spec_loads(tmp_path):
    files = named_files(doc("spec/reference.md"))
    assert {"reference.json", "answers.jsonl"} <= set(files) and any(name.startswith("honest/") for name in files)
    write_files(tmp_path, files)
    reference = folder.load(tmp_path)
    shown = [line for line in files["answers.jsonl"].splitlines() if line.strip()]
    assert len(reference.run.answers) == len(shown) >= 4 and reference.honest and reference.honest[0].answers
    assert reference.kind in KINDS and reference.tests and reference.statistics()
    assert any(a.first_token for a in reference.run.answers) and reference.prompt_tokens()
    assert json.loads(files["reference.json"])["format"] == folder.FORMAT
    assert set(json.loads(files["reference.json"])) == {
        "format", "id", "label", "kind", "model", "weights", "seed", "seeds", "reasoning", "same_service", "source", "tests"}


def test_the_reference_spec_names_every_kind_and_every_statistic():
    text = doc("spec/reference.md")
    for name in (*KINDS, *STATISTIC_KEYS, "probe-runs", "folder", "same_service", "seed", "seeds", "weights"):
        assert f"`{name}`" in text, name
    listed = ", ".join(f"`{kind}`" for kind in KINDS[:-1]) + f" or `{KINDS[-1]}`"
    assert text.count(listed) == 2 and "OIV refuses a reference of any other kind" in text


def test_the_seeds_paragraph_names_every_mechanism_that_reads_a_seed_of_its_own():
    section = part(doc("spec/reference.md"), "Seeds")
    seeded = [m.NAME for m in (text_audit, first_token, token_count) if "seed_for(NAME)" in inspect.getsource(m)]
    assert seeded == [text_audit.NAME, first_token.NAME]
    for name in seeded:
        assert f"`{name}`" in section, name
    assert "always splits" not in section


def service_list() -> dict:
    (example,) = [block for block in fenced(part(doc("spec/reference.md"), SERVICE), "json") if '"references"' in block]
    return json.loads(example)


def test_the_service_list_in_the_reference_spec_is_one_the_fetch_command_takes():
    section, listing = part(doc("spec/reference.md"), SERVICE), service_list()
    (entry,) = fetch._entries(listing)
    (row,) = listing["references"]
    assert listing["format"] == fetch.SERVICE_FORMAT and f"`{fetch.SERVICE_FORMAT}`" in section
    assert entry.id == row["id"] and {file.name for file in entry.files} >= set(fetch.REQUIRED)
    assert any(file.path.endswith(".gz") for file in entry.files) and any(file.name.startswith("honest/") for file in entry.files)
    assert set(row) == {"id", "label", "kind", "model", "reasoning", "same_service", "weights", "files"} and row["kind"] in KINDS
    for key in (*listing, *row, "path", "bytes", "sha256"):
        assert f"`{key}`" in section, key


def test_the_reference_spec_states_what_the_fetch_command_refuses_as_the_code_has_it():
    section = part(doc("spec/reference.md"), SERVICE)
    for cap in (fetch.MAX_LIST, fetch.MAX_FILE, fetch.MAX_UNPACKED):
        assert cap % 10**6 == 0 and f"{cap // 10**6} MB" in section, cap
    assert fetch.MAX_FETCH % 10**9 == 0 and f"{fetch.MAX_FETCH // 10**9} GB" in section
    assert f"{fetch.MAX_HONEST} honest runs" in section and "free" in section
    assert fetch._plain("x" * 100) and not fetch._plain("x" * 101) and "100 characters" in section
    for words in ("401", "404", "503", "`Authorization`", "`Bearer`", "`https://`", "`http://`", "`honest/`", "redirect", "proxy",
                  "`SSL_CERT_FILE`",
                  *(f"`{host}`" for host in fetch.LOCAL), *(f"`{name}`" for name in fetch.REQUIRED)):
        assert words in section, words
    assert str(Config().cache).endswith("/.cache/oiv") and "`~/.cache/oiv/references`" in section
    for flag in ("--url", "--token-file", "--into", "--only"):
        assert flag in commands()["fetch"] and f"`{flag}`" in section, flag


def test_the_reference_spec_states_the_waits_and_the_other_numbers_of_a_fetch_as_the_code_has_them():
    section = part(doc("spec/reference.md"), SERVICE)
    for seconds in (fetch.TIMEOUT, fetch.REQUEST_LIMIT, fetch.FETCH_LIMIT):
        assert f"{seconds} s" in section, seconds
    assert f"{fetch.MAX_TOKEN:,} characters" in section and f"`{fetch.HIDDEN}`" in section
    for words in ("403", "`User-Agent`", "`oiv`", "`.fetching-`", "mode 0700", "`chmod 600`", "`.jsonl`", "`.gz`", "visible ASCII",
                  "try again later", "the case of their letters", "from the keyboard", "free some space", "`\\u00e9`"):
        assert words in section, words
    for setting in (*fetch.DECIDED, *fetch.KEPT):      # what the folder decides and what the config may keep, as the command words it
        assert f"`{setting}`" in section, setting


def test_the_entry_the_reference_spec_shows_is_the_one_the_fetch_command_prints(tmp_path):
    (row,) = service_list()["references"]
    (shown,) = [block for block in fenced(part(doc("spec/reference.md"), SERVICE), "toml") if "[[reference]]" in block]
    (entry,) = tomllib.loads(shown)["reference"]
    fetched = fetch.Fetched(id=row["id"], path=Path(entry["path"]), label=row["label"], kind=row["kind"], model=row["model"],
                            same_service=row["same_service"], weights=row["weights"], files=(), bytes=0)
    assert fetch.entry(fetched) == shown
    assert made_up(entry["path"]) and entry["path"].endswith("/references/" + row["id"])
    (tmp_path / "config.toml").write_text(shown, encoding="utf-8")
    assert [(r.id, r.adapter) for r in load_config(tmp_path / "config.toml").references] == [(row["id"], "folder")]


def test_the_service_settings_the_reference_spec_shows_load(tmp_path):
    (shown,) = [block for block in fenced(part(doc("spec/reference.md"), SERVICE), "toml") if "[service]" in block]
    (tmp_path / "config.toml").write_text(shown, encoding="utf-8")
    config = load_config(tmp_path / "config.toml")
    secure, host, _, _ = fetch._address(config.service_url)
    assert secure and host.endswith(".example") and made_up(tomllib.loads(shown)["service"]["token_file"])
    assert set(tomllib.loads(shown)["service"]) == {"url", "token_file"}


# readings ---------------------------------------------------------------------------------
def test_the_reading_spec_states_the_marks_and_names_as_the_code_has_them():
    text = doc("spec/reading.md")
    for constant in (text_audit.MARK, text_audit.STRICT, text_audit.PSEUDO_AUDITS):
        assert str(constant) in text, constant
    for name in (*MECHANISMS, "match", "differs", "not-enough", "label_at", "cap", "same_service"):
        assert f"`{name}`" in text, name
    assert f"{first_token.FACTOR} times" in text and f"{decibans.CAP:g} dB" in text and f"{1 - decibans.ALPHA:.0%}" in text


def test_the_reading_spec_words_results_as_the_code_does():
    text, reference = doc("spec/reading.md"), make_reference()
    shown = [wording.NOT_ENOUGH, wording.TOO_FEW, decibans.FEW, decibans.NOBODY, decibans.EVEN,
             wording.verdict(None, None, 3.0).text, wording.verdict(reference, None, 3.0, is_reference=True).text]
    shown += [wording.verdict(reference, db, 3.0).text.replace(reference.label, "").strip() for db in (5.0, -5.0)]
    for words in shown:
        assert words in text, words


def test_the_reading_spec_shows_the_figure_with_its_words():
    label = re.search(r"<title>([^<]+)</title>", doc("docs/figures/decibans.svg"))[1]
    assert f'src="../docs/figures/decibans.svg" width="100%" alt="{label}"' in doc("spec/reading.md")


# the scale --------------------------------------------------------------------------------
NUMBERS = ("LINE", "LINES", "SHARE", "SHAPE", "QUESTION_CAP", "HOST_PART", "SETUP_LEAST", "WIDTH")


def test_the_evidence_spec_gives_every_number_of_the_scale_the_value_the_code_has():
    listed = table(doc("spec/evidence.md"), "Name in the code")
    number = lambda value: isinstance(value, (int, float)) and not isinstance(value, bool)
    held = {name: value for name, value in vars(evidence).items()
            if name.isupper() and (number(value) or (isinstance(value, tuple) and all(map(number, value))))}
    assert tuple(listed) == tuple(held) == NUMBERS, "every number the scale is built on, in the order the code has them"
    for name, value in held.items():
        said = " to ".join(f"{one:g}" for one in value) if isinstance(value, tuple) else f"{value:g}"
        assert listed[name][0] == said and listed[name][1], name


def test_the_formula_in_the_evidence_spec_is_the_one_the_code_works_out():
    text = doc("spec/evidence.md")
    (formula,) = [block.strip() for block in fenced(text, "text") if block.startswith("points = ")]
    (factor,) = set(re.findall(r"`(\(1 - SHARE\)[^`]+)`", text))  # what an answer multiplies the odds for "differs" by
    assert factor in formula and "`Rule.points`" in text
    known = {"log10": math.log10, "SHARE": evidence.SHARE, "SHAPE": evidence.SHAPE}
    for place in (1.0, 0.5, 0.2, 0.01, 0.001):
        points = eval(formula.partition(" = ")[2], {"__builtins__": {}}, {**known, "place": place})
        assert points == pytest.approx(Rule().points(place)), place
        assert eval(factor, {"__builtins__": {}}, {**known, "place": place}) == pytest.approx(10 ** (-points / 10)), place


def test_the_evidence_spec_states_what_follows_from_the_numbers_as_the_code_gives_it():
    text, rule = doc("spec/evidence.md"), Rule()
    said = flat(text)
    shown = table(text, "Place")
    assert len(shown) >= 4 and all(cells[0] == f"{rule.points(float(place)):+.1f}" for place, cells in shown.items())
    turning = evidence.SHAPE ** (1 / (1 - evidence.SHAPE))  # the place at which an answer adds nothing
    assert rule.points(turning) == pytest.approx(0, abs=1e-9) and f"while its place is over about {turning:.1f} " in said
    assert f"in fewer than {math.ceil(rule.line / rule.points(1.0))} responses" in said
    steps = 200_000
    mean = sum(rule.points((n + 0.5) / steps) for n in range(steps)) / steps  # over a place that is spread evenly
    assert f"a response adds {mean:.2f} points on average" in said and f"about {round(rule.line / mean)} responses away" in said
    assert f"it takes {math.ceil(rule.line / rule.question_cap)} prompts or more" in said
    assert f"A reference with 20 responses to a prompt reads {20 // evidence.HOST_PART} of the host's" in said
    lines = (evidence.LINES[0], evidence.LINE, evidence.LINES[1])
    assert {line: cells[0] for line, cells in table(text, "Line").items()} == {f"{line:g}": f"at most {100 * 10 ** (-line / 10):g}%" for line in lines}
    assert "`10 ** (-L / 10)`" in text and f"a chance of at most {10 ** (-evidence.LINE / 10):.0%}" in said
    assert 10 ** (evidence.LINE / 10) == 100 and "odds of 100 to 1" in said
    assert "ever reaches 100 with a chance of at most 1 in 100" in said and "as many as 1 in 100 can read Differs at the usual line" in said
    assert all(rule.points(n / 1000) <= rule.points(1.0) for n in range(1, 1001)) and "No response adds more than the most usual one" in said
    assert f"an unusual response {evidence.SHARE * 10:g} times in 10 (`SHARE`)" in said
    assert "`tests/test_evidence.py`" in text and (ROOT / "tests" / "test_evidence.py").exists()


def test_an_answer_is_placed_among_the_answers_of_the_reference_as_the_evidence_spec_says():
    text = flat(doc("spec/evidence.md"))
    assert ("the share of the responses to that prompt that are less usual than it is. To that OIV adds a part of the share that are as usual as it is, "
            "with the new response among those") in text
    # one word. Pear is held twice and Apple once, so a new word is as usual as Apple, and no answer is less usual
    assert evidence.Words(["Pear", "Pear", "Apple"]).add("Fig") == (0.0, 0.5)
    assert evidence.Words(["Pear", "Pear", "Apple"]).add(" pear.") == (0.25, 1.0) and "without case and without punctuation at its edges" in text
    # longer answers, place by place over the first characters and no further
    assert evidence.Texts(["ab", "ab", "zz"]).add("\n ab") == (0.25, 1.0) and "after any white space at its start" in text
    same = "a" * evidence.WIDTH
    assert evidence.Texts([same + "x", same + "y"]).add(same + "z") == (0.0, 1.0)
    assert f"over its first {evidence.WIDTH} characters" in text and f"each of the {evidence.WIDTH} places" in text
    # the draw
    seed, question = "0123456789abcdef/session-1", WIDE[0]
    whole = int.from_bytes(hashlib.sha256(f"{seed}\n{question}\n3".encode()).digest()[:8], "big")
    assert evidence.drawn(seed, question, 3) == (whole + 1) / 2 ** 64
    assert ("OIV joins the three with line breaks. It reads the first 8 bytes of the hash as a whole number. "
            "It adds 1 to that number and divides by 2 to the power of 64") in text
    # it says where in the stretch of its equals an answer lands, and the place gives the points
    reference, rule = wide_reference(), Rule()
    assert "one-word" in reference.tests[question.split("-")[0]]["statistics"]
    held = reference.run.texts()[question]
    usual = Counter(held).most_common(1)[0][0]
    low, high = evidence.Words(held).add(usual)
    reading = Evidence(reference, seed=seed)
    assert reading.add(turns([Answer(question, usual)])[0]) and low < high
    points = rule.points(low + evidence.drawn(seed, question, 0) * (high - low))
    assert reading.trail == [pytest.approx(max(points, -rule.question_cap))]


def test_the_evidence_spec_names_the_reasons_the_findings_and_the_notes_as_the_code_does():
    text = doc("spec/evidence.md")
    passed = table(part(text, "What is passed over and counted"), "Counted as")
    assert list(passed) == [evidence.FAILED, evidence.UNKNOWN, evidence.OTHER_SETTINGS, evidence.ENOUGH, evidence.AFTER]
    assert all(f"`{name}`" in passed[evidence.OTHER_SETTINGS][0] for name in evidence.COMPARED)
    stops = table(part(text, "When it stops"), "Where the pointer is")
    assert {(cells[0].strip("`"), cells[1]) for cells in stops.values()} == {
        (found, studio_words.OUTCOMES[found]) for found in ("match", "differs", "not-enough")}
    notes = part(text, "The two notes and why they decide nothing")
    assert tuple(table(notes, "Mechanism")) == NOTES and SCALE not in NOTES
    for found in (verify.SAME, verify.OTHER):
        assert f"`{found}`" in notes and studio_words.OUTCOMES[found] in flat(notes), found
    setups = part(text, "Several references and honest setups")
    assert f"`{evidence.ELSEWHERE}`" in setups and "`SETUP_LEAST`" in setups
    for name, owner in (("drawn", evidence), ("in_turn", evidence), ("stop_at", evidence), ("outcome_of", verify)):
        assert f"`{name}`" in text and callable(getattr(owner, name)), name
    kept = Evidence(wide_reference(), seed="a").summary()
    for name in ("seed", "trail", "passed", "leading", "setups"):
        assert name in kept and f"`{name}`" in text, name


def test_a_reading_is_made_the_way_the_evidence_spec_says():
    text = flat(doc("spec/evidence.md"))
    # the seed of a stored session, and of a host that is asked now
    assert "the start of the hash of the reference's responses, a slash and the session's id" in text
    assert verifying._seed(SimpleNamespace(run_digest="0123456789abcdef" * 4), "session-1") == "0123456789abcdef/session-1"
    code = inspect.getsource(verifying.read)
    assert "_seed(reference, about)" in code and 'f"asked/{secrets.token_hex(8)}"' in code
    assert "read(library, choices, turns, job, subject.session, exclude, ask)" in inspect.getsource(verifying.verify)
    assert "a random number made before the first prompt goes out" in text
    # the order
    order = [Answer("t1-w00", "a"), Answer("t1-w00", "b"), Answer("t1-w01", "c")]
    assert [turn.answer for turn in evidence.in_turn(turns(order))] == ["a", "c", "b"] and "then the second to each" in text
    assert inspect.signature(ask.run).parameters["workers"].default > 1 and "OIV keeps several calls on their way at a time" in text
    # a reading that stops looks at nothing after it
    result = Judge(wide_reference()).judge(turns(Sampler(taste=2).answers(8, seed=5)), [SCALE], seed="a")
    (found,) = result.parts
    assert found.outcome == "differs" and found.detail["passed"] == {} and result.answers < result.total == 8 * len(WIDE)
    assert "its report counts none under the last reason" in text


def test_the_evidence_spec_names_its_sources_and_the_older_text_audit_names_its_own():
    (sources,) = fenced(part(doc("spec/evidence.md"), "Sources"), "text")
    for words in ("Vladimir Vovk, Ilia Nouretdinov and Alex Gammerman", "Testing Exchangeability On-Line", "ICML 2003", "Jean Ville", "1939",
                  "Irena Gao, Percy Liang and Carlos Guestrin", "Model Equality Testing: Which Model Is This API Serving?"):
        assert words in flat(sources), words
    said = flat(doc("spec/evidence.md"))
    for cited in ("(Vovk, Nouretdinov and Gammerman, 2003)", "(Ville, 1939)", "(Gao, Liang and Guestrin, 2025)"):
        assert cited in said, cited
    assert "(Gao, Liang and Guestrin, 2025)" in flat(part(doc("spec/reading.md"), "Text audit")) and "(evidence.md#sources)" in doc("spec/reading.md")


def test_the_new_specs_accuse_nobody_and_give_no_chance_that_a_host_is_honest():
    for name in ("spec/evidence.md", "spec/threats.md"):
        text = flat(doc(name).lower())
        for claim in ("verified", "same weights", "cheat", "fraud", "fake", "dishonest", "liar"):
            assert claim not in text, (name, claim)
    said = flat(doc("spec/evidence.md"))
    assert "none is a statement about a host's honesty" in said and "They are not the chance that either description is true" in said
    assert "The upper line carries no such bound for every changed host" in said


# results ----------------------------------------------------------------------------------
def test_the_result_spec_states_every_number_as_the_code_has_it():
    text = flat(doc("spec/results.md"))
    marks = table(part(doc("spec/results.md"), "Lines and marks"), "Mechanism")
    assert sorted(marks) == sorted(METHODS) == sorted(MECHANISMS)
    assert marks[SCALE][1] == f"{DEFAULT_MARKS[SCALE]:g} points either way" and DEFAULT_MARKS[SCALE] == evidence.LINE
    assert marks["token-count"][1].startswith(f"{DEFAULT_MARKS['token-count']},")
    assert marks["first-token"][1].startswith(f"{first_token.FACTOR} times the largest distance") and DEFAULT_MARKS["first-token"] == first_token.FACTOR
    assert f"between {evidence.LINES[0]:g} and {evidence.LINES[1]:g} points" in text
    notes = flat(part(doc("spec/results.md"), "The notes"))
    assert (MANY_ANSWERS, MANY_HELD) == (10, 30) and "a prompt has fewer than ten responses" in notes and "fewer than thirty" in notes
    assert f"{samples.LEVEL:.0%} of {samples.FIRST_DRAWS:,} pretend sessions" in notes
    assert f"{samples.LEAST_QUESTIONS} prompts or more, each with {samples.POOL} honest responses or more" in notes
    assert first_token.MIN_REQUESTS == 2 and "two responses to a prompt" in notes
    size = asking.Size()
    asked = flat(part(doc("spec/results.md"), "What a host is asked"))
    assert f"{size.answers} responses, spread over up to {size.questions} prompts" in asked
    assert f"{size.firsts} prompts in all, once each" in asked and f"{size.counts} prompts, once each" in asked
    assert f"once for every {evidence.HOST_PART} responses the reference holds" in asked
    assert str(text_audit.MARK) not in text, "the mark of the measure before the scale"


def test_the_result_spec_names_the_results_the_findings_and_the_parts_of_a_report():
    text = doc("spec/results.md")
    plain = lambda shown: shown.replace(chr(0x2019), chr(39))
    for shown in ("match", "differs", "unclear"):
        assert f"| {plain(studio_words.OUTCOMES[shown])} |" in part(text, "The three results"), shown
    findings = table(part(text, "What one mechanism finds"), "In a report")
    assert {name: cells[0] for name, cells in findings.items()} == {
        name: plain(shown) for name, shown in studio_words.OUTCOMES.items() if name != "unclear"}
    report = reports.make(Result("match", (), 8, 8), at=1_800_000_000.0, host="Alpha", model="model-x", session=None, kind="session", names={}, reference=[], asked=None)
    listed = part(text, "Reports")
    assert f"`{reports.FORMAT}`" in listed
    for field in (*report, "id", "seal", *reports.part_of(verify.Part(SCALE, "match"), "Text audit")):
        assert f"`{field}`" in listed, field
    kept = Evidence(wide_reference(), seed="a").summary()
    named = {name.strip("` ") for row in table(listed, "In `detail`") for name in row.split(",")}
    assert named == set(kept) and all(f"`{name}`" in listed for name in kept["rule"])


def test_the_authentication_spec_gives_the_numbers_of_the_code():
    text, rule = flat(doc("spec/authentication.md")), Rule()
    assert f"A request needs at least {authentication.LEAST} responses. {authentication.USUAL} stand ready at first, and at most {authentication.MOST} go out at once." in text
    assert f"One response moves the pointer by at most {rule.points(1.0):.2f} points toward Matches." in text
    assert f"So Matches takes at least {authentication.fewest()} responses, and about {authentication.needed(0)} on average for a host that serves the real model." in text
    assert f"Differs takes responses to at least {math.ceil(rule.line / rule.question_cap)} different prompts." in text
    assert authentication.fewest() > authentication.LEAST and f"So {authentication.LEAST} responses can end at Differs or at Can't tell, and never at Matches." in text


def test_the_authentication_spec_names_everything_a_request_and_its_copies_hold(tmp_path):
    """The names come from a request that went the whole way, so a field that is added later has to be written down too."""
    text = doc("spec/authentication.md")
    held = table(part(text, "The file of a request"), "Field")
    named = {name.strip("` ") for row in held for name in row.split(",")}
    kept, message = authentic(tmp_path)
    assert named == {"format", *kept} and f"`{authentication.FORMAT}`" in text
    steps = table(part(text, "The record"), "Step")
    assert set(steps) == {step["did"] for step in kept["record"]} == {"sent", "ran", "asked", "ended"}
    for step in kept["record"]:
        assert set(re.findall(r"`(\w+)`", " ".join(steps[step["did"]]))) == set(step) - {"did", "at"}, step["did"]
    copies = part(text, "What a copy holds")
    for copy in (kept["sent"][0][0], message, message["steps"][0]):
        assert all(f"`{name}`" in copies for name in copy), copy.keys()
    assert "It leaves out the host, the time and the price." in flat(copies)


def authentic(tmp_path) -> tuple[dict, dict]:
    """What the file of a request holds after every kind of step, and the copy of a message of a coding session."""
    write_jsonl(tmp_path / "runs" / "one.jsonl", [line(f"q{n}", "Lamp") for n in range(12)])
    (session,), kept_in = discover(Source(name="made-up", runs=tmp_path / "runs")), home.Home(tmp_path / "data")
    book, copies = authentication.Authentications(kept_in), authentication.copies(session, load_turns(session), range(12))
    id = book.open(session, "Alpha", copies[:10], authentication.AT_RANDOM, 12)
    found = reports.part_of(verify.Part(SCALE, "unclear", value=1.0, mark=20.0, answers=10), "Text audit") | {"mechanism": SCALE}
    book.ran(id, 1, ["Text audit"], verifying.Found("unclear", [found], [{"id": "made-up", "digest": "a"}], 10, 10))
    book.ask(id, 1)
    book.send(id, copies[10:], authentication.BY_HAND, 2)
    book.end(id, "unclear", reports.Reports(kept_in))
    return json.loads(book.path(id).read_text(encoding="utf-8")), authentication.copies(message_session(), MESSAGES, [1])[0]


def test_the_authentication_spec_gives_the_line_of_each_share():
    rows = table(part(doc("spec/authentication.md"), "Several mechanisms that decide"), "Share")
    assert len(rows) >= 3
    for share, cells in rows.items():
        shares = {SCALE: float(share)} | ({"lamp-test": 1 - float(share)} if float(share) < 1 else {})
        line = together.lines(shares, evidence.LINE)[SCALE]
        assert cells == [f"{10 ** (line / 10):,.0f}", studio_words.far(line)], share


def test_the_authentication_spec_names_what_a_program_gets_and_what_it_gives_back():
    spec = part(doc("spec/authentication.md"), "A program as a mechanism")
    assert {name.strip("` ") for row in table(spec, "Setting") for name in row.split(",")} == set(settings._EACH["program"][0])
    gets, gives = map(json.loads, fenced(spec, "json"))
    copy = {"question": "t1-fruit", "prompt": "Name a fruit.", "settings": {"seed": 4}, "response": "Apple", "prompt_tokens": 9, "completion_tokens": 2}
    assert gets == programs._line(1, copy, ("text",)), "what every program gets"
    rows = table(spec, "When `needs` names")
    assert set(rows) == set(settings.COPIED)
    for need, (said,) in rows.items():
        more = programs._line(1, copy, ("text", need))
        assert all(f"`{name}`" in said for name in more if more[name] != gets.get(name)), need
    assert programs._numbers("Lamp test", json.dumps(gives).encode(), 1) == [(gives["differs"], gives["matches"])]
    text = flat(spec)
    assert f"at most {programs.HIGHEST:,}" in text and f"more than {programs.MEGABYTES} MB" in text and programs.HAIR == 1e-9 and "one part in a billion" in text
    assert f"The usual is {settings.Program.minutes} and the most is 1440" in text


def test_the_result_spec_names_what_a_report_keeps_of_a_program(tmp_path, monkeypatch):
    monkeypatch.setattr(programs, "_shut", lambda name: lambda *folders: ())
    listed, found = part(doc("spec/results.md"), "Reports"), run_program(home.Home(tmp_path / "data"), made(tmp_path, STEADY))
    assert {name.strip("` ") for row in table(listed, "In `detail` of a program") for name in row.split(",")} == set(found.detail)
    assert f"the method `{found.method}`" in flat(listed) and "`lines` gives the line of each mechanism by its name" in flat(listed)


def test_the_docs_say_that_a_report_opens_each_response_and_keeps_none_of_the_texts():
    results, readme = part(doc("spec/results.md"), "Reports"), part(doc("README.md"), "How a verification works")
    assert "| `mechanisms` |" in results and "`run`" in results  # where a host that was asked left what it said
    assert "opens each response beside the reference's own responses to the same prompt" in flat(results)
    assert "Every response of a reading opens in its report." in flat(readme) and "the report file holds none of them" in flat(readme)
    assert reports_page.GONE in flat(results)


def test_the_result_spec_words_a_difference_as_a_report_does():
    (shown,) = fenced(part(doc("spec/results.md"), "The three results"), "text")
    report = {"outcome": "differs", "reference": [{"id": "r", "label": "the maker's service"}],
              "mechanisms": [{"method": SCALE, "outcome": "differs", "reference": "r"}]}
    assert flat(shown) == studio_words.conclusion(report)


def test_the_example_config_quotes_a_result_as_a_report_words_it():
    report = {"outcome": "match", "reference": [{"id": "r", "label": "the maker's service"}],
              "mechanisms": [{"method": SCALE, "outcome": "match", "reference": "r"}]}
    said = studio_words.conclusion(report).rstrip(".")
    assert f'# The label finishes the result, as in "{said}".' in doc("config.example.toml")


# the older reading ------------------------------------------------------------------------
def test_the_docs_mark_what_the_replay_command_still_uses_as_the_older_reading():
    for name in ("spec/results.md", "spec/reading.md", "spec/rules.md", "README.md"):
        text = flat(doc(name))
        assert "older reading" in text and "`oiv replay`" in text, name
    for name in ("spec/results.md", "spec/reading.md", "spec/rules.md"):
        assert "](evidence.md)" in doc(name), name
    assert "`src/oiv/score`" in doc("spec/results.md") and "`src/oiv/score`" in doc("spec/reading.md")
    # and it is so. The replay measures and weighs with the modules of the older reading, and none of them reads the scale
    older = [pipeline, calibrate, decibans, score_result, wording, text_audit]
    assert "from oiv.score" in inspect.getsource(pipeline) and "TextAudit" in inspect.getsource(pipeline)
    assert not any("oiv.evidence" in inspect.getsource(module) for module in older)
    assert "from oiv.evidence import" in inspect.getsource(verify), "what the studio reads with"


# threats ----------------------------------------------------------------------------------
def test_the_threats_page_covers_every_case_and_sends_the_reader_on():
    text = doc("spec/threats.md")
    rows = [[cell.strip() for cell in line.strip("|").split("|")] for line in text.splitlines() if line.startswith("| ")][1:]
    assert len(rows) == 6 and all(len(cells) == 4 and all(cells) for cells in rows)
    for who in ("a host", "a reference", "a router", "the buyer's machine", "a proof"):
        assert any(who in cells[0] for cells in rows), who
    for target in ("evidence.md", "results.md", "reference.md", "live.md", "proofs.md"):
        assert f"]({target})" in text, target
    said = flat(text)
    assert f"fewer than {evidence.SHARE * 10:g} responses in 10 unusual" in said
    assert f"in at most 1 reading in {10 ** (evidence.LINE / 10):g} at the usual line" in said
    assert part(text, "What stays out of scope").count("\n- ") >= 5


# proofs -----------------------------------------------------------------------------------
def test_the_example_proof_in_the_spec_is_read_as_a_session(tmp_path):
    text = doc("spec/proofs.md")
    about = json.loads(named_files(text)["about.json"])
    assert about["format"] == proofs.FORMAT and f"longer than {proofs.PATIENCE:g} seconds" in text
    folder_of = tmp_path / "proofs" / "first-example"
    folder_of.mkdir(parents=True)
    (folder_of / "about.json").write_text(json.dumps(about), encoding="utf-8")
    for name, content in (("question.txt", "Name one fruit."), ("answer.txt", "Pear"), ("proof", "made up")):
        (folder_of / name).write_text(content, encoding="utf-8")
    (session,) = proofs.discover(Source(name="proved", runs=tmp_path / "proofs", adapter="proofs", verifier=tmp_path / "none"))
    assert not session.error and session.claimed_model == about["model"]
    proven = proofs.load(session)
    assert (proven.made_with, proven.note) == (about["made_with"], about["note"])
    table = part(text, "`about.json`")
    assert all(f"`{field}`" in table for field in about)
    code, called = inspect.getsource(proofs.verify), part(text, "The verifier")
    assert all(f'"{field}"' in code and f"| `{field}` |" in called for field in ("verified", "reason", "found", "pins", "weak", "lines", "model", "proof_ms"))
    assert "<verifier> <folder> [--answer <file>] [--proof <file>] [--trusted <file>] [--toys]" in called and '"--toys"' in code
    assert all(f"| `{word}` |" in called for word in (proofs.CONSISTENT, proofs.OTHER, proofs.NOT_PASSED, proofs.ALARM))
    assert f'`"pins": "{proofs.BUYER}"`' in called and f"`{proofs.HOST}`" in called
    (tmp_path / "config.toml").write_text(fenced(text, "toml")[0], encoding="utf-8")
    (entry,) = load_config(tmp_path / "config.toml").sources
    assert entry.adapter == "proofs" and (ROOT / "verifiers" / entry.verifier.name).is_file() and entry.trusted["weights"] and entry.toys is False


def test_the_proof_spec_says_what_the_program_for_flashprove_2_does_and_where_it_stops():
    import runpy
    program = runpy.run_path(str(ROOT / "verifiers" / "flashprove-2"), run_name="read")
    text, section = " ".join(doc("spec/proofs.md").split()), " ".join(part(doc("spec/proofs.md"), "FlashProve 2").split())
    assert f"a group of {program['GROUP']} responses" in section and f"a group of {program['GROUP']} responses" in program["ENDS"][6][3]
    assert all(f"`{phrase}`" in section for phrase in (*program["WEAK"], program["SAMPLED"], *program["LINES"]))
    assert set(studio_words.PROOF_WEAK) <= {*program["WEAK"], program["SAMPLED"]}, "a sentence for a weak point that no verifier here names"
    assert set(studio_words.PROOF_LACKS) == {proofs.HOST, proofs.UNUSED, proofs.OTHER, proofs.CONSISTENT, proofs.NOT_PASSED, proofs.ALARM}
    for status, (word, _, found, _) in program["ENDS"].items():
        assert f"| {status} and `{word}`" in section, status
        assert not found or found in (proofs.CONSISTENT, proofs.NOT_PASSED, proofs.ALARM) and f"`found` is `{found}`" in section, status
    for limit in ("does not yet tie them to a text you sent", "ends as consistent at best", "is not handed to the client yet", "The host sees the text it proves",
                  "from somebody other than the host", "a fixed-point form of the weights", '`"pins": "host"`'):
        assert limit in section, limit
    for gone in ("exactly", "cannot have another fingerprint reported", "has to be one that the client's own list names", '"toy": true', "No reference is needed"):
        assert gone not in text, gone
    results = part(doc("spec/proofs.md"), "What a proof says")
    assert all(f"| {studio_words.PROOF_OUTCOMES[shown].replace(chr(0x2019), chr(39))} |" in results for shown in ("match", "differs", "unclear"))
    assert "not proved for the weights you trust" in results and "says nothing about other responses of the same host" in text
    readme = " ".join(doc("README.md").split())
    assert "no reference is needed" not in readme and "enough for that system's own example" not in readme and "Holds, Does not hold or Can't tell" in readme
    for name in ("README.md", "spec/proofs.md"):
        assert "from the model's maker or from somebody else you trust" in " ".join(doc(name).split()), name


# Guardrails -------------------------------------------------------------------------------
def test_the_live_spec_says_what_the_gate_does_as_the_code_has_it():
    text = " ".join(doc("spec/live.md").split())
    listed = f"{', '.join(str(n) for n in gate.EVERY[:-1])} or {gate.EVERY[-1]}"
    others = " and ".join(f"{status} at `{path}`" for path, status in gate.STOPS.items())
    assert listed in text and "`x-should-retry: false`" in text and f"{gate.REFUSED} in the chat form, {others}" in text
    assert f"the chat form at `{gate.CALLS}`" in text
    status, headers, body = gate.refusal(f"No host of model-x passed. {gate.TAIL}")
    assert status == 422 and headers["x-should-retry"] == "false"
    assert json.loads(body) in [json.loads(block) for block in fenced(doc("spec/live.md"), "json")]
    for state in (gate.PAID, gate.HELD, gate.PASSED, gate.FAILED, gate.STOPPED, gate.ALLOWED):
        assert f"`{state}`" in text, state


def test_the_live_spec_says_how_the_one_rule_picks_a_host_as_the_code_has_it():
    from oiv.prices import Listing
    text = " ".join(doc("spec/live.md").split())
    assert "cheapest first" in text and "(3 x prompt + completion) / 4" in text and gate.blended(Listing("a", "A", 1.0, 5.0)) == 2.0
    assert f"at most {gate.TRIES - 1} cheaper hosts, then the host in use" in text
    assert f"at most {gate.TRIES} hosts" in text and gate.DAY == 86400 and "younger than one day" in text and "older than one hour" in text
    assert gate.NAMELESS in text and gate.RAISE in text and all(f"`{field}`" in text for field in gate.AWAY)
    assert f"{gate.NONE}." in text and "Let calls through" in text and "survives a restart" in text


def test_the_docs_say_what_a_hold_is_and_what_verifying_may_cost_as_the_code_has_it():
    spec, readme = " ".join(doc("spec/live.md").split()), " ".join(doc("README.md").split())
    first, *more = (seconds // 60 for seconds in gate.WAITS)
    assert all(seconds % 60 == 0 for seconds in gate.WAITS) and gate.HOUR == 3600
    waits = f"after {first} minute, and after {', '.join(str(n) for n in more[:-1])} and {more[-1]} minutes when that happens again in a row"
    assert waits in spec and waits in readme and f"Later tries come every {more[-1]} minutes." in spec
    amount = lambda dollars: f"${dollars:g}"
    assert f"from {', '.join(amount(cap) for cap in gate.CAPS[:-1])} and {amount(gate.CAPS[-1])}. It stays {amount(gate.CAP)} unless you choose another amount" in spec
    assert f"which is {amount(gate.CAP)} unless you choose another amount" in readme and gate.CAP in gate.CAPS
    for text in (spec, readme):
        assert "A hold stops the next call and nothing more." in text
        assert f"{gate.PACE} unless you choose another number" in text or f"at most {gate.PACE} calls between two verifications" in text
        assert "You pay the router" in text and "what the router reported" in text
        assert "Calls on their way at the same moment come on top. So do calls that go out while OIV asks the host again." in text
        assert "A host can tell the two apart." in text
    for said in (gate.__doc__, readme, spec):
        assert "paid only" not in said and "pay back" not in said, "no more is promised than a call that is not sent"


def test_the_file_the_live_spec_shows_is_the_one_that_connects_opencode(tmp_path, monkeypatch):
    from oiv import opencode_config
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    opencode_config.connect("http://127.0.0.1:8740/v1", home.Home(tmp_path / "data"))
    made = tmp_path / "opencode" / "plugins" / "oiv"
    written = json.loads((made / "oiv.json").read_text(encoding="utf-8"))
    section = part(doc("spec/live.md"), "OpenCode")
    shown, = [json.loads(block) for block in fenced(section, "json")]
    assert re.fullmatch(r"[0-9a-f]{64}", written["secret"]) and not re.search(r"[0-9a-f]{16}", shown["secret"]), "the spec shows no secret"
    assert {**written, "secret": shown["secret"]} == shown and "`plugins/oiv`" in section
    assert sorted(path.name for path in made.iterdir()) == ["oiv.json", "server.js", "tui.js"] and all(f"`{path.name}`" in section for path in made.iterdir())
    assert not (tmp_path / "opencode" / "opencode.json").exists() and "OIV does not read or change your own config." in " ".join(section.split())


def test_the_live_spec_says_how_the_plugin_knows_the_studio_as_the_code_has_it(tmp_path, monkeypatch):
    from oiv import opencode_config
    from oiv.studio.pages import standing
    section = " ".join(part(doc("spec/live.md"), "OpenCode").split())
    assert f"`{standing.ADDRESS}`" in section and "HMAC-SHA256" in section and "hashlib.sha256" in inspect.getsource(opencode_config.proof)
    assert "32 random bytes" in section and "secrets.token_hex(32)" in inspect.getsource(opencode_config.connect)
    assert "Neither side ever sends it." in section and "only their owner can read" in section
    assert "takes the studio's port while the studio is off" in section, "what it guards against"
    assert "the short time between that response and the call" in section, "what stays open"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    kept = home.Home(tmp_path / "data")
    opencode_config.connect("http://127.0.0.1:8740/v1", kept)
    for name in ("server.js", "tui.js"):
        part_of_it = (tmp_path / "opencode" / "plugins" / "oiv" / name).read_text(encoding="utf-8")
        assert standing.ADDRESS in part_of_it and "createHmac(\"sha256\"" in part_of_it, name
    plugin = (tmp_path / "opencode" / "plugins" / "oiv" / "server.js").read_text(encoding="utf-8")
    status, said = re.search(r"status: (\d+), headers", plugin).group(1), re.search(r'const off = \(kept\) => `(.+?)`', plugin).group(1)
    assert f"status {status}" in section and "`x-should-retry: false`" in section
    assert said.split("${")[0].strip() in section, "the sentence OpenCode shows while the studio is off"


def test_a_notice_in_opencode_is_promised_for_its_terminal_interface_alone():
    """Only the terminal part of the plugin can show a notice. The window of OpenCode's app shows the sentence of a call that was not sent."""
    plugin = (ROOT / "integrations" / "opencode" / "tui.js").read_text(encoding="utf-8")
    assert "context.ui.toast.show" in plugin and "toast" not in (ROOT / "integrations" / "opencode" / "server.js").read_text(encoding="utf-8")
    for page in ("README.md", "spec/live.md"):
        for sentence in re.split(r"(?<=[.?])\s+", " ".join(doc(page).split())):
            if re.search(r"\bnotices?\b", sentence) and "OpenCode" in sentence:
                assert "terminal interface" in sentence, (page, sentence)
    own = doc("integrations/opencode/README.md")
    assert "notice" not in part(own, "What you see in OpenCode") and "/oiv" not in part(own, "What you see in OpenCode")
    assert "notice" in part(own, "What its terminal interface adds") and "`/oiv`" in part(own, "What its terminal interface adds")


def test_the_reference_spec_says_which_settings_a_folder_decides_and_which_the_config_may_set():
    from oiv import pipeline
    section = " ".join(part(doc("spec/reference.md"), "A reference in the config").split())
    assert "`kind`, `weights` and `model` come from the folder's `reference.json`" in section
    assert "OIV refuses an entry that gives another value" in section and "`label` and `same_service` are yours to set" in section
    code = inspect.getsource(pipeline._held_to_its_folder)
    assert 'for setting in ("kind", "weights", "model")' in code
    assert '"label" in config.stated' in code and '"same_service" in config.stated' in code
    assert "Keep the two in agreement" not in section


def test_the_docs_say_a_run_is_known_by_its_answers_and_not_by_its_file():
    section = " ".join(part(doc("spec/reference.md"), "Honest runs").split())
    assert "the same prompts and responses in the same order" in section
    for name in ("README.md", "spec/reference.md", "spec/reading.md"):
        text = " ".join(doc(name).split())
        assert "session's own file" not in text and "session's file is" not in text, name
        assert "session whose file is" not in text, name


def test_the_reference_spec_says_what_the_scale_does_with_honest_runs_and_with_honest_setups_elsewhere():
    runs = " ".join(part(doc("spec/reference.md"), "Honest runs").split())
    assert "yardstick a session is measured with" not in runs, "the scale places responses among the reference's own, and no spread is its unit"
    assert f"{evidence.SETUP_LEAST} responses to a prompt or more, in the median" in runs and "a scale of its own" in runs
    assert "`oiv replay`" in runs, "the spread of the honest runs is the unit of the older reading only"
    whole = " ".join(doc("spec/reference.md").split())
    assert "No mechanism reads it" not in whole
    assert f"| `{evidence.ELSEWHERE}` |" in doc("spec/reference.md") and "reads it as an honest setup" in whole
    assert "The Attack page does not offer it" in whole
    brought = SimpleNamespace(altered=[SimpleNamespace(name=f"{evidence.ELSEWHERE}--other-software", answers=[]), SimpleNamespace(name="4-bit--small.copy", answers=[])])
    assert [name for name, _ in attack.copies(brought)] == ["4-bit--small.copy"]


def test_the_readme_privacy_lines_name_everything_the_program_writes():
    privacy = " ".join(part(doc("README.md"), "Privacy").split())
    assert "The program writes one thing" not in privacy
    assert "`oiv fetch` writes each reference it downloads as a folder" in privacy
    assert "`~/.cache/oiv/references`" in privacy and "`--into`" in privacy
    assert "removes the cache and the references fetched into it" in privacy


def test_the_readme_has_a_part_on_every_admin_page_and_says_which_file_holds_responses():
    readme = doc("README.md")
    pages, did = part(readme, "Admin pages"), part(readme, "What you can do with it")
    assert len(ADMIN) == 4 and "Four pages serve the owner." in pages
    for _, label, _, _ in ADMIN.values():
        assert f"### {label}\n" in pages, label
    assert f"| Audit | {ADMIN['requests'][1]}, for the admin |" in did and "| Audit | Authenticate |" in did
    assert "`models` under `[studio]`" in pages and "opens no connection" in flat(pages)
    assert "A request for an authentication does hold prompts and responses, the ones you sent." in flat(part(readme, "Privacy"))
    assert "the two admin pages" not in readme


def test_the_docs_name_every_setting_the_config_takes_and_say_that_others_are_refused():
    source = part(doc("spec/probe-runs.md"), "A source in the config")
    assert all(f"`{name}`" in source for name in settings._EACH["source"][0])
    reference = part(doc("spec/reference.md"), "A reference in the config")
    assert all(f"`{name}`" in reference for name in settings._EACH["reference"][0])
    example = doc("config.example.toml")
    for section in ("studio", "service"):
        assert f"[{section}]" in example
        assert all(re.search(rf"^#?{name} = ", example, re.M) for name in settings._ONCE[section]), section
    assert all(f"[display.{name}]" in example for name in settings._ONCE["display"])
    assert all(re.search(rf"^#?{name} = ", example, re.M) for name in settings._EACH["validation"][0])
    assert all(re.search(rf"^#?{name} = ", example, re.M) for name in settings._EACH["program"][0])
    assert all(re.search(rf"^#?{name} = ", example, re.M) for name in ("verifier", "trusted", "toys")) and "fingerprint = " not in example
    readme = " ".join(doc("README.md").split())
    assert "OIV refuses a config that holds a section or a setting it does not know, or a value of the wrong kind. The refusal names what it found." in readme
    said = " ".join(reference.split())
    assert "required for `folder`" in said and "required for `probe-runs`" in said


def test_the_docs_say_what_is_masked():
    from oiv import redact
    privacy = " ".join(part(doc("README.md"), "Privacy").split())
    # every shape the code knows is named by its word, and so are the rules for text
    assert all(f"`{word.strip()}" in privacy for word, _ in redact._SHAPES)
    for said in ("`Basic`", "`Authorization` header", "the user and password inside an address", "`name=value` pair",
                 "only when its value has one of those shapes"):
        assert said in privacy, said


def test_no_doc_speaks_of_a_switch_a_page_or_a_result_that_is_gone():
    for name in (*DOCS, "config.example.toml", "docs/figures/make_figures.py", "docs/figures/how-it-works.svg", "docs/figures/scale.svg"):
        text = " ".join(doc(name).lower().split())
        for gone in ("presenting", "host names hidden", "rules page", "rules tab", "not replayed yet", "no reference loaded for this model",
                     "for every session, a replay"):
            assert gone not in text, (name, gone)


# the studio, as the readme walks through it ------------------------------------------------
def test_the_readme_leads_with_the_studio_and_names_its_button_as_the_page_does():
    text = doc("README.md")
    start = part(text, "Quick start")
    assert ">Authenticate</button>" in doc("src/oiv/studio/templates/sessions.html") and "Press Authenticate." in start
    assert ">Verify inference</button>" in doc("src/oiv/studio/templates/verification.html") and "press Verify inference" in flat(start)
    assert "uv run oiv studio" in start and "uv run oiv replay" not in start
    for page in ("Sessions", "Verification mechanisms", "Guardrails"):
        assert part(text, page), page
    table = part(text, "What you can do with it")
    assert all(f"| {step} |" in table for step in ("Attest", "Audit", "Prove", "Pay", "Attack", "Report"))


def test_the_readme_speaks_of_no_part_of_the_studio_that_is_gone():
    said = " ".join(doc("README.md").split())
    for gone in ("tall row", "sample prompt", "in the samples", "Each row", "Verify inference integrity", "Not measured"):
        assert gone not in said, gone


def test_the_readme_words_results_as_the_studio_does():
    shown = part(doc("README.md"), "How a verification works")
    for outcome in ("match", "differs", "unclear"):
        assert f"| {studio_words.OUTCOMES[outcome].replace(chr(0x2019), chr(39))} |" in shown, outcome


def test_the_readme_states_the_outcome_rule_as_the_scale_has_it():
    readme = doc("README.md")
    section = flat(part(readme, "How a verification works"))
    assert 10 ** (evidence.LINE / 10) == 100 and "odds of 100 to 1" in section
    assert f"a chance of at most {10 ** (-evidence.LINE / 10):.0%}" in section and "in at most 1 reading in 100 at the usual line" in section
    assert f"an unusual response {evidence.SHARE * 10:g} times in 10" in section
    for gone in ("over its mark", "more difference than the real model shows with itself", "z-score", "as distributions"):
        assert gone not in flat(readme), gone
    decides = table(part(readme, "Verification mechanisms"), "Mechanism")
    names = {method: name for method, (name, _, _) in library.STANDARD.items()}
    assert all("note" in decides[names[method]][1] for method in NOTES)
    assert all(decides[name][1] == "Matches or Differs" for name in (names[SCALE], "Proof"))


def test_the_readme_links_every_spec_and_these_tests_read_every_spec():
    readme = doc("README.md")
    specs = sorted(f"spec/{path.name}" for path in (ROOT / "spec").glob("*.md"))
    assert specs == sorted(name for name in DOCS if name.startswith("spec/")) and {"spec/evidence.md", "spec/threats.md"} <= set(specs)
    for name in specs:
        assert f"]({name})" in readme, name


def test_the_example_config_says_what_the_scale_makes_of_an_honest_run_and_what_still_uses_the_older_reading():
    comments = flat(" ".join(line[2:] for line in doc("config.example.toml").splitlines() if line.startswith("# ")))
    assert f"One that holds {evidence.SETUP_LEAST} responses to a prompt or more, in the median, is a scale of its own" in comments
    assert "which still uses the older reading (spec/rules.md)" in comments and "made with the older reading (spec/reading.md)" in comments
    assert "so a result repeats from run to run" not in comments, "the seed of a reference is no longer what fixes a reading"
    for target in re.findall(r"spec/[\w.-]+\.md", comments):
        assert (ROOT / target).exists(), target


def test_the_readme_names_the_mechanisms_and_the_adapters_there_are():
    text = doc("README.md")
    assert all(f"| {name} |" in part(text, "Verification mechanisms") for name in [*(name for name, _, _ in library.STANDARD.values()), "Proof"])
    assert all(f"| `{adapter}` |" in part(text, "Sessions") for adapter in settings.ADAPTERS["source"])


# the figures ------------------------------------------------------------------------------
SHOWN = {"how-it-works.svg": ("README.md",), "scale.svg": ("README.md", "spec/evidence.md"), "decibans.svg": ("spec/reading.md",)}
NEW_LOOK = ("how-it-works.svg", "scale.svg")  # decibans.svg belongs to the older reading and keeps the look it was drawn in


def script() -> dict:
    """Everything the script that draws the figures holds, by name."""
    return runpy.run_path(str(ROOT / "docs/figures/make_figures.py"))


def figure(name: str) -> tuple[str, str, str]:
    """A figure as it is stored, its title and the words drawn in it."""
    svg = doc(f"docs/figures/{name}")
    return svg, re.search(r"<title>([^<]+)</title>", svg)[1], " ".join(re.findall(r"<text[^>]*>([^<]+)</text>", svg))


def test_the_figures_are_the_ones_their_script_draws_and_each_doc_says_what_its_figure_shows():
    drawn = script()["FIGURES"]
    assert set(drawn) == set(SHOWN) == {path.name for path in (ROOT / "docs/figures").glob("*.svg")}
    for name, pages in SHOWN.items():
        svg, label, _ = figure(name)
        assert svg == drawn[name](), name
        for page in pages:
            up = "" if page == "README.md" else "../"
            assert doc(page).count(f'src="{up}docs/figures/{name}" width="100%" alt="{label}"') == 1, (name, page)
    assert "docs/figures/scale.svg" in part(doc("README.md"), "How a verification works")
    assert "docs/figures/scale.svg" in doc("spec/evidence.md").split("\n\n")[2], "it comes after the first paragraph"


def test_the_first_figure_tells_four_things_in_order_and_words_the_results_as_the_studio_does():
    svg, label, words = figure("how-it-works.svg")
    told = ("A reference is made once for each model, from a source you trust", "responses are read against it, one at a time",
            "response moves a pointer on one scale", "stops at the first of two lines", "the result goes into a report")
    for said in (label, words):
        places = [said.index(one) for one in told]
        assert places == sorted(places), said
    assert re.findall(r">(\d)</text>", svg) == ["1", "2", "3", "4"], "the order is the point, so each step has a plain numeral"
    plain = lambda shown: shown.replace(chr(0x2019), chr(39))
    for outcome in ("match", "differs", "unclear"):
        assert studio_words.OUTCOMES[outcome] in words and plain(studio_words.OUTCOMES[outcome]) in label, outcome
    runs_out = f"{studio_words.OUTCOMES['unclear']} when the responses run out between the lines"
    assert runs_out in words and plain(runs_out) in label
    assert "how far the responses lie" not in label, "that was the measure before the scale"


def test_the_two_readings_in_the_scale_figure_are_what_the_scale_makes_of_made_up_answers():
    drawn, (_, label, words) = script(), figure("scale.svg")
    assert drawn["LINE"] == evidence.LINE
    reference = wide_reference()
    for name, taste, outcome in (("MATCHES", 1, "match"), ("DIFFERS", 2, "differs")):
        reading = Evidence(reference, seed="a")
        for turn in evidence.in_turn(turns(Sampler(taste=taste).answers(8, seed=5))):
            reading.add(turn)
        trail = drawn[name]
        assert reading.outcome == outcome and trail == [round(position, 2) for position in reading.trail], name
        assert evidence.stop_at(trail, evidence.LINE) == (outcome, len(trail), trail[-1]), "it stopped at the first response that reached a line"
        took = rf"(?<!\d){studio_words.plural(len(trail), 'response')}"  # 5 responses are not found inside 115 responses
        assert re.search(took, words) and re.search(took, label) and studio_words.points(trail[-1]) in words, name
    assert "made-up responses" in words and "made-up responses" in label


def test_the_scale_figure_draws_a_reading_the_way_the_studio_does():
    drawn, (svg, label, _) = script(), figure("scale.svg")
    dots = {(float(x), float(y)) for x, y in re.findall(r'<circle cx="([\d.]+)" cy="([\d.]+)"', svg)}
    for trail in (drawn["MATCHES"], drawn["DIFFERS"]):
        view = chart.scale({"method": SCALE, "mark": evidence.LINE, "detail": {"trail": trail}}, *drawn["CHART"])
        assert f'd="{view["path"]}"' in svg, "the way the pointer took"
        assert (view["dot"]["x"], view["dot"]["y"]) in dots, "the dot at the end"
        for said in (*view["names"].values(), view["label"]["text"], view["count"]["text"]):
            assert f">{said}</text>" in svg, said
        assert all(name in label for name in view["names"].values())
    assert svg.count("stroke-dasharray") == 4, "two dotted lines for each reading"


def test_the_new_figures_wear_the_look_of_the_studio_and_keep_the_writing_rules():
    light = dict(re.findall(r"--([\w-]+): light-dark\((#[0-9a-f]{6}),", doc("src/oiv/studio/static/studio.css")))
    grays = {light[name] for name in ("page", "surface", "ink", "ink-2", "ink-3", "line", "line-strong")}
    sides = {light["toward-match"], light["toward-differ"]}
    for name in NEW_LOOK:
        svg, label, words = figure(name)
        assert sides <= set(re.findall(r"#[0-9a-fA-F]{3,8}\b", svg)) <= grays | sides, name
        assert not re.search(rf'<text[^>]* fill="(?:{"|".join(sides)})"', svg), "a word is ink, and a disc or a wash beside it carries the side"
        assert f'fill="{light["surface"]}" stroke="{light["line"]}"' in svg and 'rx="10"' in svg, "a paper sheet of its own, for a light and a dark page"
        for outside in ("<style", "<script", "<image", "<use", "href", "url(", "@import", "font-face", "Gradient", "<filter"):
            assert outside not in svg, (name, outside)
        assert not re.search(r"whether|\bcheck|[:;\u2013\u2014]|\b(?:verified|cheat|honest)", f"{label} {words}", re.I), name


# what the docs say about files that cannot be read and commands that stop ------------------
UNREADABLE = "This file could not be read"


def test_the_docs_list_the_result_of_a_file_that_could_not_be_read():
    from oiv import pipeline
    assert f'"{UNREADABLE}"' in inspect.getsource(pipeline)  # the result as the code words it
    assert f"| {UNREADABLE} |" in part(doc("spec/reading.md"), "How a result is worded")


def test_the_probe_run_spec_says_what_follows_when_a_field_holds_another_type():
    line = " ".join(part(doc("spec/probe-runs.md"), "A line").split())
    for said in (UNREADABLE, "OIV shows the session with every line and does not score it until the file is mended", "the first such line",
                 "a time in milliseconds is not", "OIV refuses a reference with such a line",
                 "passed over, as a token the host did not list"):
        assert said in line, said
    # the example of what a page says is what the code says about such a line
    assert f"`{probe_runs._problem({'status': 200, 'pt': '12'})}`" in line
    # every field the code holds to its type is named in that paragraph
    held = set(re.findall(r'"([a-z]+)"', inspect.getsource(probe_runs._problem))) - {"status", "ts"}
    paragraph = line[line.index("OIV never guesses at a field that holds another type"):]
    assert held and all(f"`{name}`" in paragraph for name in held | {"status", "ts"}), held


def test_the_readme_gives_every_status_a_command_ends_with():
    section = part(doc("README.md"), "When something is wrong")
    shown = {int(n) for n in re.findall(r"^\| `(\d+)` \|", section, re.MULTILINE)}
    ended = {int(n) for n in re.findall(r"\b(?:return|else) (\d+)\b", inspect.getsource(cli))}
    assert shown == ended | {2} == {0, 1, 2, 130}  # 2 is also what a wrong flag ends with
    said = " ".join(section.split())
    for words in ("says why in one line", "Ctrl-C", "kept, and the next run carries on from there", "started over",
                  "It is not compared until the file is mended", "the last read that worked", "what could not be read again"):
        assert words in said, words
    again = said[said.index("The studio reads its files again"):]
    for watched in ("the config", "the rules file", "a routes or prompt file", "OpenCode's database", "a run file it could not read", "a run file is added or removed"):
        assert watched in again[:again.index("If that fails")], watched
    assert "The studio reads its files again when one of these changes. " in again, "a short sentence, then each thing it watches"
    assert "A reference is looked up each time a session is opened" in again


def test_the_reference_spec_says_a_file_an_entry_names_has_to_exist():
    from oiv.references import probe_runs as read_in_place
    section = " ".join(part(doc("spec/reference.md"), "A reference read from probe-run files").split())
    assert "A file that one of these three settings names has to exist" in section
    assert "would change what OIV holds a session against" in section
    # one refusal in the code for each of the three settings
    assert inspect.getsource(read_in_place._load).count("does not exist") == 3


def test_the_readme_says_where_the_validation_table_is_kept_and_what_a_failed_fetch_leaves():
    privacy = " ".join(part(doc("README.md"), "Privacy").split())
    assert '"validation.txt"' in inspect.getsource(cli._validate)       # a file beside the database, as the code has it
    assert "`validation.txt`" in privacy and "the last validation table, and the letter" not in privacy
    assert "by their owner alone" in privacy
    assert "It holds none of your prompts and responses" in privacy
    assert str(home.DEFAULT) == "~/.local/share/oiv" and f"`{home.DEFAULT}`" in privacy
    fetching = " ".join(part(doc("README.md"), "Fetching references").split())
    assert "A fetch that fails or is stopped from the keyboard leaves the folder as it was" in fetching
    assert "for this account alone" in fetching


def test_the_spec_of_an_authentication_names_every_word_of_the_guide():
    spec = part(doc("spec/authentication.md"), "The guide")
    assert set(table(spec, "Word")) == {*guide.HOLDS, *guide.PROMPTS}
    for name in [*guide.TEXTS, *guide.MORE, "gives", "needs", guide.DECIDES, guide.NOTE]:
        assert f"`{name}`" in spec, name
    assert "`guide` under `[studio]`" in flat(spec) and "OIV runs none of them." in flat(spec)


def test_the_page_on_samples_says_what_the_code_does():
    from oiv import catalog, samples
    from oiv.studio.pages.sessions import HINTS
    text = doc("spec/samples.md")
    counted = {name: int(cells[0]) for name, cells in table(part(text, "The ten frames"), "Frame").items()}
    assert counted == {samples.NAMES[kind]: samples.FRAMES.count(kind) for kind in samples.FRAMES}
    said = flat(part(text, "The ten frames"))
    assert f"takes {samples.LEAST} samples or more" in said and f"up to {samples.MOST} in all" in said and f"{samples.WORDS} words or more" in said and f"a script of {samples.SCRIPT} lines or more" in said
    assert HINTS[samples.LONG] == f"{samples.WORDS} words or more"
    listed = {who: cells[0] for who, cells in table(part(text, "The mechanisms on the list"), "Who").items()}
    assert listed == {name: ", ".join(one.name for one in catalog.CATALOG if one.where == where) for where, name, _ in catalog.GROUPS}
    fields = re.findall(r"(?m)^\| ((?:`\w+`(?:, )?)+) \|", part(text, "What OIV keeps"))
    assert re.findall(r"`(\w+)`", " ".join(fields)) == [field.name for field in fields_of(samples.Set)]
