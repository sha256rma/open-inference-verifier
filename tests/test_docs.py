"""The docs are held to the code. Examples in them have to load, and names in them have to exist."""
import argparse
import inspect
import json
import re
import tomllib
from pathlib import Path

from helpers import make_reference
from oiv import asking, cli, config as settings, fetch, gate, home, library, reports
from oiv.config import DEFAULT_PORT, Config, Source, load_config
from oiv.mechanisms import first_token, samples, text_audit, token_count
from oiv.references import folder
from oiv.references.model import KINDS, STATISTIC_KEYS
from oiv.rules.model import MECHANISMS, RESULT_KEYS, RULE_KEYS, WHEN_KEYS, load_rules, parse_rules
from oiv.score import decibans, wording
from oiv.sessions import probe_runs, proofs, proxy_db
from oiv.sessions.probe_runs import discover, load_turns
from oiv.verify import MANY_ANSWERS, MANY_HELD, Result
from oiv.studio import words as studio_words
from oiv.studio.records import LABELS

ROOT = Path(__file__).resolve().parents[1]
DOCS = ["README.md", "spec/results.md", "spec/reference.md", "spec/proofs.md", "spec/live.md", "spec/probe-runs.md", "spec/rules.md", "spec/reading.md"]
PATH_KEYS = {"runs", "questions", "routes", "proxy_db", "path", "reference_run", "honest_runs", "rules", "cache", "data", "database", "verifier",
             "text_audit", "text_audit_honest", "first_token", "token_file"}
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
    assert text.count(listed) == 2 and "any other kind than these three" in text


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


# results ----------------------------------------------------------------------------------
def test_the_result_spec_states_every_number_as_the_code_has_it():
    text = " ".join(doc("spec/results.md").split())
    few = part(doc("spec/results.md"), "Few answers")
    assert str(text_audit.MARK) in text and f"{first_token.FACTOR} times the largest distance" in text
    assert (MANY_ANSWERS, MANY_HELD) == (10, 30) and "With fewer than ten answers to a question" in text and "fewer than thirty" in text
    for number in (samples.POOL, samples.LEAST_QUESTIONS, samples.DRAWS, samples.FIRST_DRAWS):
        assert f"{number:,}" in few, number
    assert f"{samples.LEVEL:.0%}" in few and f"{samples.MIN_ANSWERS} answers to each of {samples.LEAST_QUESTIONS} questions" in " ".join(few.split())
    size = asking.Size()
    asked = part(doc("spec/results.md"), "What a host is asked")
    assert f"{size.texts} questions, each up to {size.times} times" in asked and f"{size.firsts} questions in all" in asked and f"{size.counts} questions, once each" in asked


def test_the_result_spec_names_the_results_the_mechanisms_and_the_parts_of_a_report():
    text = doc("spec/results.md")
    for shown in ("match", "differs", "unclear"):
        assert f"| {studio_words.OUTCOMES[shown].replace(chr(0x2019), chr(39))} |" in part(text, "The three results"), shown
    assert all(f"| `{name}` |" in part(text, "Marks") for name in MECHANISMS)
    report = reports.make(Result("match", (), 8, 8), at=1_800_000_000.0, host="Alpha", model="model-x", session=None, kind="session", names={}, reference=[], asked=None)
    listed = part(text, "Reports")
    assert f"`{reports.FORMAT}`" in listed
    for field in report:
        assert f"`{field}`" in listed, field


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
    assert f"a group of {program['GROUP']} answers" in section and f"a group of {program['GROUP']} answers" in program["ENDS"][6][3]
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
    assert "not proved for the weights you trust" in results and "says nothing about other answers of the same host" in text
    readme = " ".join(doc("README.md").split())
    assert "no reference is needed" not in readme and "enough for that system's own example" not in readme and "Holds, Does not hold or Can't tell" in readme
    for name in ("README.md", "spec/proofs.md"):
        assert "from the model's maker or from somebody else you trust" in " ".join(doc(name).split()), name


# live calls -------------------------------------------------------------------------------
def test_the_live_spec_says_what_the_gate_does_as_the_code_has_it():
    text = " ".join(doc("spec/live.md").split())
    listed = f"{', '.join(str(n) for n in gate.EVERY[:-1])} or {gate.EVERY[-1]}"
    assert listed in text and "status 422" in text and "`x-should-retry: false`" in text
    status, headers, body = gate.refusal("Example did not pass: this call was not sent and nothing was paid for it.")
    assert status == 422 and headers["x-should-retry"] == "false"
    assert json.loads(body) in [json.loads(block) for block in fenced(doc("spec/live.md"), "json")]
    for state in (gate.PAID, gate.HELD, gate.PASSED, gate.FAILED, gate.STOPPED):
        assert f"`{state}`" in text, state


def test_the_setting_the_live_spec_shows_is_the_one_that_connects_opencode(tmp_path, monkeypatch):
    from oiv import opencode_config
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    opencode_config.connect("http://127.0.0.1:8740/v1")
    written = json.loads((tmp_path / "opencode" / "opencode.json").read_text(encoding="utf-8"))
    assert written in [json.loads(block) for block in fenced(part(doc("spec/live.md"), "OpenCode"), "json")]


def test_the_reference_spec_says_which_settings_a_folder_decides_and_which_the_config_may_set():
    from oiv import pipeline
    section = " ".join(part(doc("spec/reference.md"), "A reference in the config").split())
    assert "`kind`, `weights` and `model` come from the folder's `reference.json`" in section
    assert "is refused" in section and "`label` and `same_service` are yours to set" in section
    code = inspect.getsource(pipeline._held_to_its_folder)
    assert 'for setting in ("kind", "weights", "model")' in code
    assert '"label" in config.stated' in code and '"same_service" in config.stated' in code
    assert "Keep the two in agreement" not in section


def test_the_docs_say_a_run_is_known_by_its_answers_and_not_by_its_file():
    section = " ".join(part(doc("spec/reference.md"), "Honest runs").split())
    assert "the same questions and answers in the same order" in section
    for name in ("README.md", "spec/reference.md", "spec/reading.md"):
        text = " ".join(doc(name).split())
        assert "session's own file" not in text and "session's file is" not in text, name
        assert "session whose file is" not in text, name


def test_the_readme_privacy_lines_name_everything_the_program_writes():
    privacy = " ".join(part(doc("README.md"), "Privacy").split())
    assert "The program writes one thing" not in privacy
    assert "`oiv fetch` writes each reference it downloads as a folder" in privacy
    assert "`~/.cache/oiv/references`" in privacy and "`--into`" in privacy
    assert "removes the cache and the references fetched into it" in privacy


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
    assert all(re.search(rf"^#?{name} = ", example, re.M) for name in ("verifier", "trusted", "toys")) and "fingerprint = " not in example
    readme = " ".join(doc("README.md").split())
    assert "a section or a setting the program does not know" in readme and "is refused" in readme
    said = " ".join(reference.split())
    assert "required for `folder`" in said and "required for `probe-runs`" in said


def test_the_docs_say_what_is_masked():
    from oiv import redact
    privacy = " ".join(part(doc("README.md"), "Privacy").split())
    # every shape the code knows is named by its word, and so are the rules for text
    assert all(f"`{word.strip()}" in privacy for word, _ in redact._SHAPES)
    for said in ("`Basic`", "`Authorization` header", "the user and password inside an address", "`name=value` pair",
                 "only when the value has one of those shapes"):
        assert said in privacy, said


def test_no_doc_speaks_of_a_switch_a_page_or_a_result_that_is_gone():
    for name in (*DOCS, "config.example.toml", "docs/figures/make_figures.py", "docs/figures/how-it-works.svg"):
        text = " ".join(doc(name).lower().split())
        for gone in ("presenting", "host names hidden", "rules page", "rules tab", "not replayed yet", "no reference loaded for this model",
                     "for every session, a replay"):
            assert gone not in text, (name, gone)


# the studio, as the readme walks through it ------------------------------------------------
def test_the_readme_leads_with_the_studio_and_names_its_button_as_the_page_does():
    text = doc("README.md")
    start = part(text, "Quick start")
    assert ">Verify inference</button>" in doc("src/oiv/studio/templates/sessions.html") and "press Verify inference" in start
    assert "uv run oiv studio" in start and "uv run oiv replay" not in start
    for page in ("Sessions", "Verification mechanisms", "Live calls"):
        assert part(text, page), page
    table = part(text, "What you can do with it")
    assert all(f"| {step} |" in table for step in ("Attest", "Audit", "Prove", "Pay", "Attack", "Report"))


def test_the_readme_speaks_of_no_part_of_the_studio_that_is_gone():
    said = " ".join(doc("README.md").split())
    for gone in ("tall row", "sample prompt", "in the samples", "Each row", "Verify inference integrity", "Not measured"):
        assert gone not in said, gone


def test_the_readme_words_results_as_the_studio_does():
    table = part(doc("README.md"), "What a result means")
    for outcome in ("match", "differs", "unclear"):
        assert f"| {studio_words.OUTCOMES[outcome].replace(chr(0x2019), chr(39))} |" in table, outcome


def test_the_readme_names_the_mechanisms_and_the_adapters_there_are():
    text = doc("README.md")
    assert all(f"| {name} |" in part(text, "Verification mechanisms") for name in [*(name for name, _, _ in library.STANDARD.values()), "Proof"])
    assert all(f"| `{adapter}` |" in part(text, "Sessions") for adapter in settings.ADAPTERS["source"])


def test_the_figures_are_the_ones_their_script_draws_and_the_readme_says_what_they_show():
    import runpy
    drawn = runpy.run_path(str(ROOT / "docs/figures/make_figures.py"))
    assert doc("docs/figures/how-it-works.svg") == drawn["how_it_works"]()
    assert doc("docs/figures/decibans.svg") == drawn["scale"]()
    label = re.search(r"<title>([^<]+)</title>", doc("docs/figures/how-it-works.svg"))[1]
    assert f'src="docs/figures/how-it-works.svg" width="100%" alt="{label}"' in doc("README.md")


# what the docs say about files that cannot be read and commands that stop ------------------
UNREADABLE = "This file could not be read"


def test_the_docs_list_the_result_of_a_file_that_could_not_be_read():
    from oiv import pipeline
    assert f'"{UNREADABLE}"' in inspect.getsource(pipeline)  # the result as the code words it
    assert f"| {UNREADABLE} |" in part(doc("spec/reading.md"), "How a result is worded")


def test_the_probe_run_spec_says_what_follows_when_a_field_holds_another_type():
    line = " ".join(part(doc("spec/probe-runs.md"), "A line").split())
    for said in (UNREADABLE, "is shown with every line and is not scored until the file is mended", "the first such line",
                 "a time in milliseconds is not", "A reference with such a line is refused",
                 "passed over, as a token the host did not list"):
        assert said in line, said
    # the example of what a page says is what the code says about such a line
    assert f"`{probe_runs._problem({'status': 200, 'pt': '12'})}`" in line
    # every field the code holds to its type is named in that paragraph
    held = set(re.findall(r'"([a-z]+)"', inspect.getsource(probe_runs._problem))) - {"status", "ts"}
    paragraph = line[line.index("A field that holds another type"):]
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
    for watched in ("the config", "the rules file", "a routes or question file", "OpenCode's database", "a run file it could not read", "a run file is added or removed"):
        assert watched in again[:again.index(". ")], watched
    assert "A reference is looked up each time a session is opened" in again


def test_the_reference_spec_says_a_file_an_entry_names_has_to_exist():
    from oiv.references import probe_runs as read_in_place
    section = " ".join(part(doc("spec/reference.md"), "A reference read from probe-run files").split())
    assert "A file that one of these three settings names has to exist" in section
    assert "would change what a session is held against" in section
    # one refusal in the code for each of the three settings
    assert inspect.getsource(read_in_place._load).count("does not exist") == 3


def test_the_readme_says_where_the_validation_table_is_kept_and_what_a_failed_fetch_leaves():
    privacy = " ".join(part(doc("README.md"), "Privacy").split())
    assert '"validation.txt"' in inspect.getsource(cli._validate)       # a file beside the database, as the code has it
    assert "`validation.txt`" in privacy and "the last validation table, and the letter" not in privacy
    assert "by their owner alone" in privacy
    assert "It holds none of your prompts and answers" in privacy
    assert str(home.DEFAULT) == "~/.local/share/oiv" and f"`{home.DEFAULT}`" in privacy
    fetching = " ".join(part(doc("README.md"), "Fetching references").split())
    assert "A fetch that fails or is stopped from the keyboard leaves the folder as it was" in fetching
    assert "for this account alone" in fetching

