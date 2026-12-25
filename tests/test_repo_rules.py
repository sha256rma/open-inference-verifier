import subprocess
from pathlib import Path

import pytest

import repo_rules
from oiv.platforms import PLATFORMS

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


def test_a_module_that_opens_connections_for_others_is_reported_however_it_is_imported(tmp_path):
    module = tmp_path / "m.py"
    module.write_text("from oiv import wire, redact\nimport oiv.ask\nfrom oiv.fetch import fetch\n\ndef later():\n    from oiv.hub import official\n",
                      encoding="utf-8")
    assert repo_rules.connecting_imports(module) == [
        f"{module}:1: imports oiv.wire", f"{module}:2: imports oiv.ask", f"{module}:3: imports oiv.fetch", f"{module}:6: imports oiv.hub"]


@pytest.mark.parametrize("line", ["import socket", "from oiv import wire", "from oiv.ask import run"])
@pytest.mark.parametrize("package", ["mechanisms", "score", "rules", "references"])
def test_the_packages_that_judge_answers_may_not_reach_the_network_even_through_another_module(package, line, tmp_path):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    module = tmp_path / "src/oiv" / package / "m.py"
    module.parent.mkdir(parents=True)
    module.write_text(f"{line}\n", encoding="utf-8")
    found, = repo_rules.violations(tmp_path)
    assert found.startswith(f"{module}:1: imports ")
    module.rename(tmp_path / "src/oiv/m.py")
    assert repo_rules.violations(tmp_path) == []


def test_repository_keeps_its_rules():
    assert repo_rules.violations(ROOT) == []


def test_the_maker_and_the_owner_are_not_named_and_the_platforms_may_be(tmp_path):
    path = tmp_path / "note.md"
    for word in ("Deep" + "Seek", "kartik" + "eya"):
        path.write_text(f"Sessions reached through {word} are read in place.\n", encoding="utf-8")
        assert repo_rules.text_violations(path), word
    assert [platform.name for platform in PLATFORMS] == ["OpenCode", "Routstr", "OpenRouter"]
    for platform in PLATFORMS:
        path.write_text(f"Sessions reached through {platform.name} are read in place. A config calls it {platform.id}.\n", encoding="utf-8")
        assert repo_rules.text_violations(path) == [], platform.name


def test_every_other_banned_word_is_still_banned():
    assert len(repo_rules.BANNED) == 12 and not any(platform.id in word or word in platform.id for platform in PLATFORMS for word in repo_rules.BANNED)
