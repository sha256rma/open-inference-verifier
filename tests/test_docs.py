"""The docs are held to the code. Examples in them have to load, and names in them have to exist."""
import argparse
import dataclasses
import json
import re
import tomllib
from pathlib import Path

from helpers import make_reference
from oiv import cli
from oiv.config import DEFAULT_PORT, Source, load_config
from oiv.mechanisms import first_token, text_audit
from oiv.references import folder
from oiv.references.model import KINDS, STATISTIC_KEYS
from oiv.rules.model import MECHANISMS, RESULT_KEYS, RULE_KEYS, WHEN_KEYS, load_rules, parse_rules
from oiv.score import decibans, wording
from oiv.sessions import proxy_db
from oiv.sessions.probe_runs import discover, load_turns

ROOT = Path(__file__).resolve().parents[1]
DOCS = ["README.md", "spec/reference.md", "spec/probe-runs.md", "spec/rules.md", "spec/reading.md"]
PATH_KEYS = {"runs", "questions", "routes", "proxy_db", "path", "reference_run", "honest_runs", "rules", "cache",
             "text_audit", "text_audit_honest", "first_token"}


def doc(name: str) -> str:
    path = ROOT / name
    assert path.exists(), f"{name} is not written yet"
    return path.read_text(encoding="utf-8")


def fenced(text: str, language: str = r"\w*") -> list[str]:
    """The fenced code blocks of a doc, all of them or those of one language."""
    return re.findall(rf"^```{language}\n(.*?)^```", text, flags=re.S | re.M)


def without_blocks(text: str) -> str:
    return re.sub(r"^```.*?^```", "", text, flags=re.S | re.M)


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


def test_the_example_config_loads_and_every_path_in_it_is_made_up():
    text = doc("config.example.toml")
    config = load_config(ROOT / "config.example.toml")
    assert config.sources and config.references and config.port == DEFAULT_PORT
    paths = paths_in(tomllib.loads(text))
    assert len(paths) >= 4 and all(made_up(p) for p in paths), paths


def test_the_example_config_loads_with_every_optional_setting_switched_on(tmp_path):
    text = doc("config.example.toml")
    full = switched_on(text)
    assert full != text
    (tmp_path / "config.toml").write_text(full, encoding="utf-8")
    config = load_config(tmp_path / "config.toml")
    assert all(made_up(p) for p in paths_in(tomllib.loads(full)))
    assert config.rules is not None and config.port == DEFAULT_PORT and config.validations
    assert {r.kind for r in config.references} == set(KINDS)
    assert all(r.weights for r in config.references if r.kind == "own-gpu")
    assert {r.adapter for r in config.references} == {"probe-runs", "folder"}
    assert {v.reference for v in config.validations} <= {r.id for r in config.references}
    assert {v.source for v in config.validations} <= {s.name for s in config.sources}
    assert any(s.proxy_db and s.routes and s.settings for s in config.sources)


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
    from oiv.studio.views import LABELS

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
    from oiv.studio.views import LABELS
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


def test_the_reference_spec_names_both_kinds_and_every_statistic():
    text = doc("spec/reference.md")
    for name in (*KINDS, *STATISTIC_KEYS, "probe-runs", "folder", "same_service", "seed", "seeds", "weights"):
        assert f"`{name}`" in text, name


# readings ---------------------------------------------------------------------------------
def test_the_reading_spec_states_the_marks_and_names_as_the_code_has_them():
    text = doc("spec/reading.md")
    for constant in (text_audit.MARK, text_audit.STRICT, text_audit.PSEUDO_AUDITS):
        assert str(constant) in text, constant
    for name in (*MECHANISMS, "match", "differs", "not-enough", "label_at", "cap", "same_service"):
        assert f"`{name}`" in text, name
    assert f"{first_token.FACTOR} times" in text and f"{decibans.CAP:g} dB" in text and f"{1 - decibans.ALPHA:.0%}" in text


def test_the_reading_spec_words_results_as_the_code_does():
    text = doc("spec/reading.md")
    reference = make_reference()
    own = dataclasses.replace(reference, kind="own-gpu", weights="sha256:abc")
    shown = [wording.NOT_MEASURED, wording.NOT_ENOUGH, decibans.FEW, decibans.NOBODY, decibans.EVEN,
             wording.verdict(None, None, 3.0).text, wording.verdict(reference, None, 3.0, is_reference=True).text]
    shown += [wording.verdict(reference, db, 3.0).text.replace(reference.label, "").strip() for db in (5.0, -5.0)]
    for kind in (reference, own):
        shown += [name.replace(kind.label, "").strip() for name, _ in wording.ledgers(kind, None)]
        shown += wording.limits(kind)
    shown.append(wording.ledgers(reference, None)[0][1])
    for words in shown:
        assert words in text, words
