"""An opened message of an OpenCode session. It stays inside its column whatever a model wrote."""
import re
from pathlib import Path

from test_look import rules

SHEET = (Path(__file__).resolve().parent.parent / "src" / "oiv" / "studio" / "static" / "sessions.css").read_text(encoding="utf-8")
# The part of the stylesheet that draws an opened message, as what each rule selects and what it sets.
DRAWN = rules(SHEET[SHEET.index("/* what was said to a model and what it did */"):SHEET.index("/* The verification.")])


def sets(selects: str) -> str:
    """Everything the stylesheet sets for one thing in an opened message."""
    return " ".join(found for names, found in DRAWN if selects in [name.strip() for name in names.split(",")])


# the column --------------------------------------------------------------------------------
def test_every_grid_in_an_opened_message_has_one_column_that_can_shrink():
    """A grid without this rule grows as wide as its longest line that may not wrap, and the message leaves its pane."""
    grids = [(names.strip(), found) for names, found in DRAWN if "display: grid" in found]
    assert ".message" in [names for names, _ in grids]
    for names, found in grids:
        assert re.search(r"grid-template-columns: (?:fit-content\(\d+%\) )?minmax\(0, 1fr\);", found), names


def test_words_break_anywhere_and_code_scrolls_inside_its_own_block():
    assert "overflow-wrap: anywhere" in sets(".message"), "a word of 5,000 letters has to break"
    blocks = [(names.strip(), found) for names, found in DRAWN if "white-space: pre;" in found]
    assert blocks, "code keeps its lines"
    for names, _ in blocks:
        for one in names.split(","):
            assert "overflow: auto" in sets(one.strip()) and "max-width: 100%" in sets(one.strip()), one


def test_a_line_that_may_not_wrap_is_cut_off_at_the_edge_or_holds_a_few_words_of_the_studio():
    kept = [(names.strip(), found) for names, found in DRAWN if "white-space: nowrap" in found]
    assert kept
    for names, found in kept:
        cut = all(rule in found for rule in ("min-width: 0", "overflow: hidden", "text-overflow: ellipsis"))
        assert cut or "flex: none" in found, names
