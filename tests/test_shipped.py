"""What ships with the program beside its Python. A checkout has it at the top of the repository and a wheel inside the package."""
import re
import tomllib
from pathlib import Path

from oiv import shipped

ROOT = Path(__file__).resolve().parents[1]


def test_a_checkout_finds_the_plugin_and_the_example_config_at_the_top_of_the_repository():
    assert shipped.place("integrations/opencode") == ROOT / "integrations" / "opencode"
    assert shipped.place("config.example.toml") == ROOT / "config.example.toml"


def test_an_installed_program_finds_them_inside_its_package(tmp_path, monkeypatch):
    package = tmp_path / "lib" / "site-packages" / "oiv"
    (package / "integrations" / "opencode").mkdir(parents=True)
    (tmp_path / "lib" / "integrations" / "opencode").mkdir(parents=True)
    monkeypatch.setattr(shipped, "HERE", package)
    assert shipped.place("integrations/opencode") == package / "integrations" / "opencode", "the copy inside the package wins"
    assert shipped.place("config.example.toml") == package / "config.example.toml", "what is in neither place is named where a wheel would have it"


def test_the_wheel_is_told_to_carry_everything_the_program_looks_up():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    carried = project["tool"]["hatch"]["build"]["targets"]["wheel"]["force-include"]
    looked_up = {name for path in (ROOT / "src" / "oiv").rglob("*.py") for name in re.findall(r'shipped\.place\("([^"]+)"\)', path.read_text(encoding="utf-8"))}
    assert looked_up == set(carried) == {"integrations/opencode", "config.example.toml"}
    assert all(inside == f"oiv/{name}" and (ROOT / name).exists() for name, inside in carried.items())
    assert project["tool"]["hatch"]["build"]["targets"]["wheel"]["packages"] == ["src/oiv"]


def test_the_program_is_started_by_the_name_the_docs_use():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert project["project"]["scripts"] == {"oiv": "oiv.cli:main"}
