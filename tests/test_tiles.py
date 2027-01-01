"""How a sample looks: the piece of it on a card, the picture of it, and what a picture never holds."""
import json
import re

import pytest

from oiv import samples
from oiv.sessions.opencode import Part
from oiv.studio import tiles
from test_samples import LONG_TEXT, session, step, told, tool

SECRET = "sk-or-v1-" + "a1" * 30


def sample(*parts):
    return samples.of(session(), told(step(*parts)))[-1]


@pytest.mark.parametrize("part, scene, name", [
    (tool("shell", {"command": "npm test"}, "2 passed"), "terminal", "Ran a command"),
    (tool("read", {"path": "/home/cook/pie.md"}, "water"), "terminal", "Read"),
    (tool("write", {"path": "/home/cook/pie.py", "content": "a = 1\n"}), "code", "Wrote"),
    (tool("edit", {"path": "/home/cook/pie.py", "oldString": "a = 1", "newString": "a = 2"}), "diff", "Edited"),
    (tool("shell", {"command": "python3 - <<'EOF'\na = 1\nb = 2\nc = 3\nprint(a)\nEOF"}), "code", "Ran a script"),
    (Part("text", "```python\na = 1\nb = 2\n```"), "code", "Code"), (Part("text", LONG_TEXT), "page", "Long response"), (Part("text", "Done."), "line", "Short response"),
    (Part("reasoning", "First I look."), "notes", "Thinking"), (Part("reasoning", "First I look.", seconds=12.4), "notes", "Thought for 12 s")])
def test_each_kind_has_a_look_of_its_own(part, scene, name):
    tile = tiles.tile(sample(part))
    assert tile["scene"] == scene and tile["name"] == name and tile["lines"] and tile["picture"]["paths"]


def test_a_card_shows_the_beginning_and_masks_secrets():
    tile = tiles.tile(sample(tool("shell", {"command": f"curl -H 'Authorization: Bearer {SECRET}' x"}, "\n".join(f"line {at}" for at in range(50)))))
    said = json.dumps(tile)
    assert SECRET not in said and "curl" in said and "line 1" in said and "line 40" not in said
    assert tiles.tile(sample(tool("read", {"path": "/home/cook/bakery/pie.md"})))["about"] == "pie.md"


def test_a_secret_of_many_lines_is_masked_as_a_whole():
    key = "-----BEGIN PRIVATE KEY-----\n" + "\n".join("QUJD" * 12 + str(at) for at in range(4)) + "\n-----END PRIVATE KEY-----"
    for part in (tool("shell", {"command": "cat key"}, key), tool("write", {"path": "key", "content": key}), Part("text", key)):
        assert "QUJDQUJD" not in json.dumps(tiles.tile(sample(part)))


def test_a_picture_holds_shapes_and_no_word():
    for part in (tool("edit", {"path": "pumpkin.py", "oldString": "pumpkin = 1", "newString": "pumpkin = 2"}), Part("text", "Pumpkin pie. " * 90), Part("reasoning", "Pumpkin?")):
        picture = tiles.tile(sample(part))["picture"]
        assert "umpkin" not in json.dumps(picture)
        for tone, path in picture["paths"]:
            assert re.fullmatch(r"[a-z]+", tone) and re.fullmatch(r"[MhvzaA0-9 .,-]+", path)


def test_a_picture_stays_inside_its_frame():
    wide = "x = " + "y" * 900
    for part in (tool("write", {"path": "a.py", "content": (wide + "\n") * 400}), Part("text", ("word " * 400 + "\n\n") * 9), Part("text", "w" * 5000), Part("reasoning", "think " * 900),
                 tool("shell", {"command": "a " * 400}, ("b " * 200 + "\n") * 90)):
        for _, path in tiles.tile(sample(part))["picture"]["paths"]:
            for x, y, w, h in re.findall(r"M([\d.]+) ([\d.]+)h([\d.]+)v([\d.]+)", path):
                assert 0 <= float(x) and float(x) + float(w) <= tiles.WIDE and 0 <= float(y) and float(y) + float(h) <= tiles.HIGH


def test_what_came_after_an_edit_or_an_error_wears_a_band():
    after = samples.of(session(), told(step(tool("shell", {"command": "npm test"}, exit=1), tool("read", {"path": "a"}))))[-1]
    assert tiles.tile(after)["picture"]["band"] == "error" and tiles.tile(after)["after"] == "After an error"


@pytest.mark.parametrize("part", [tool("odd", {"x": {"y": [1]}}), Part("tool", "", name="shell", status="completed", input="{broken"), tool("edit", {"path": "a"}),
                                  tool("write", {"path": "a", "content": 7}), Part("text", "```\n```\n\u0000\ud800 x")])
def test_odd_parts_still_make_a_card(part):
    tile = tiles.tile(sample(part))
    assert tile["name"] and tile["lines"] is not None and tile["picture"]["paths"] is not None
