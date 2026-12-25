"""The platforms whose sessions the program reads, and which of them a source belongs to."""
import dataclasses
from pathlib import Path

import pytest

from oiv.config import Source
from oiv.platforms import PLATFORMS, platform_of


def test_the_platforms_stand_in_the_order_a_page_lists_them():
    assert isinstance(PLATFORMS, tuple)
    assert [(platform.id, platform.name) for platform in PLATFORMS] == [("opencode", "OpenCode"), ("routstr", "Routstr"), ("openrouter", "OpenRouter")]


def test_a_platform_cannot_be_changed():
    with pytest.raises(dataclasses.FrozenInstanceError):
        PLATFORMS[0].name = "Another name"


@pytest.mark.parametrize("settings, expected", [
    ({"adapter": "opencode"}, "opencode"),
    ({"runs": Path("runs"), "proxy_db": Path("state/proxy.db")}, "routstr"),
    ({"runs": Path("runs"), "via": "openrouter"}, "openrouter"),
    ({"runs": Path("runs"), "proxy_db": Path("state/proxy.db"), "via": "openrouter"}, "routstr"),
    ({"adapter": "opencode", "via": "hub"}, "opencode"),
    ({"runs": Path("runs"), "via": "hub"}, None),
    ({"runs": Path("runs")}, None),
    ({"adapter": "proofs", "runs": Path("proofs"), "verifier": Path("verify")}, None),
])
def test_a_source_that_names_no_platform_belongs_to_the_one_its_settings_tell(settings, expected):
    found = platform_of(Source(name="past", **settings))
    assert (found.id if found else None) == expected


@pytest.mark.parametrize("settings", [{"runs": Path("runs")}, {"adapter": "opencode"}, {"runs": Path("runs"), "proxy_db": Path("state/proxy.db")}])
def test_the_platform_a_source_names_comes_before_what_its_settings_tell(settings):
    for platform in PLATFORMS:
        assert platform_of(Source(name="past", platform=platform.id, **settings)) is platform
