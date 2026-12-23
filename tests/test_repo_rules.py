from pathlib import Path

import repo_rules

ROOT = Path(__file__).resolve().parents[1]


def test_long_dash_in_a_file_is_reported(tmp_path):
    page = tmp_path / "page.md"
    page.write_text("A sentence \u2014 with a long dash.\n", encoding="utf-8")
    assert repo_rules.text_violations(page) == [f"{page}:1: long dash"]


def test_banned_word_is_reported_whatever_its_case(tmp_path):
    page = tmp_path / "notes.md"
    page.write_text("clean line\nThe " + "amgine"[::-1].title() + " story\n", encoding="utf-8")
    assert repo_rules.text_violations(page) == [f"{page}:2: banned word"]


def test_banned_word_in_a_file_name_is_reported(tmp_path):
    page = tmp_path / ("bom" + "be.txt")
    page.write_text("nothing here\n", encoding="utf-8")
    assert repo_rules.text_violations(page) == [f"{page}: file name holds a banned word"]


def test_clean_file_has_no_violations(tmp_path):
    page = tmp_path / "ok.md"
    page.write_text("Plain words, a hyphen-ated one, and 20 dB.\n", encoding="utf-8")
    assert repo_rules.text_violations(page) == []


def test_network_import_is_reported(tmp_path):
    module = tmp_path / "m.py"
    module.write_text("import json\nfrom urllib.request import urlopen\nimport httpx\n", encoding="utf-8")
    assert repo_rules.network_imports(module) == [
        f"{module}:2: imports urllib.request",
        f"{module}:3: imports httpx",
    ]


def test_the_http_clients_the_test_tools_bring_along_count_as_network_modules(tmp_path):
    module = tmp_path / "m.py"
    module.write_text("import httpx2\nfrom httpcore2 import ConnectionPool\nimport httpcore\n", encoding="utf-8")
    assert repo_rules.network_imports(module) == [
        f"{module}:1: imports httpx2",
        f"{module}:2: imports httpcore2",
        f"{module}:3: imports httpcore",
    ]


def test_repository_keeps_its_rules():
    assert repo_rules.violations(ROOT) == []


def test_the_router_the_maker_and_the_owner_are_not_named(tmp_path):
    for word in ("open" + "router", "Deep" + "Seek", "kartik" + "eya"):
        path = tmp_path / "note.md"
        path.write_text(f"Sessions reached through {word} are read in place.\n", encoding="utf-8")
        assert repo_rules.text_violations(path), word
