"""Text a model wrote, taken apart into blocks and runs. A template writes the page from these records and escapes every word."""
import random
import time

import pytest

from oiv.studio.prose import blocks, runs


def marked(found) -> list[tuple[str, str]]:
    """Each run as its words and the first letters of the marks it carries."""
    return [(run["text"], "".join(mark[0] for mark in ("bold", "italic", "code") if run[mark])) for run in found]


def words(block) -> str:
    return "".join(run["text"] for run in block["runs"])


def plain(text) -> dict:
    return {"kind": "text", "runs": [{"text": text, "bold": False, "italic": False, "code": False}]}


# blocks ------------------------------------------------------------------------------------
def test_an_empty_line_parts_two_paragraphs_and_a_line_break_stays_in_its_paragraph():
    assert blocks("Pears bake well.\n\nApples too,\nand plums.\n\n\n") == [plain("Pears bake well."), plain("Apples too,\nand plums.")]
    assert blocks("") == blocks(" \n\t\n") == []


def test_line_ends_of_every_kind_part_lines():
    assert blocks("One.\r\n\r\nTwo\rlines.") == [plain("One."), plain("Two\nlines.")]


@pytest.mark.parametrize("line, level, said", [("# Fruit", 1, "Fruit"), ("### Pears and plums ###", 3, "Pears and plums"), ("###### Six", 6, "Six"),
                                               ("  ## C# and F#", 2, "C# and F#")])
def test_a_heading_keeps_its_level_and_its_words(line, level, said):
    found, = blocks(line)
    assert (found["kind"], found["level"], words(found)) == ("heading", level, said)


@pytest.mark.parametrize("line", ["#Fruit", "####### Seven", "#", "Pears # and plums"])
def test_a_line_that_is_no_heading_stays_as_it_was_written(line):
    assert blocks(line) == [plain(line)]


def test_code_between_fences_keeps_every_letter_and_its_line_breaks():
    text = "Run this.\n```python\nfor pear in pears:\n    print('*ripe*', pear)\n\n# done\n```\nThen eat."
    assert blocks(text) == [plain("Run this."), {"kind": "code", "text": "for pear in pears:\n    print('*ripe*', pear)\n\n# done"}, plain("Then eat.")]


def test_a_fence_ends_at_one_of_its_own_kind_that_is_as_long():
    assert blocks("````\n```\npear\n```\n````") == [{"kind": "code", "text": "```\npear\n```"}]
    assert blocks("~~~\n```\n~~~\nplum") == [{"kind": "code", "text": "```"}, plain("plum")]


def test_a_fence_that_never_ends_holds_the_rest_of_the_text():
    assert blocks("```\npear\n\nplum") == [{"kind": "code", "text": "pear\n\nplum"}]


def test_a_fence_under_a_list_gives_up_the_indent_it_has_itself():
    found = blocks("1. Wash them.\n   ```sh\n   rinse pears\n     twice\n   ```\n2. Dry them.")
    assert [block["kind"] for block in found] == ["list", "code", "list"]
    assert found[1]["text"] == "rinse pears\n  twice" and (found[0]["start"], found[2]["start"]) == (1, 2)


def test_three_ticks_with_code_on_the_same_line_start_no_fence():
    assert [block["kind"] for block in blocks("```pear``` is a fruit\nand so is a plum")] == ["text"]


def test_a_list_holds_its_points_and_one_list_inside_each():
    found, = blocks("- pears\n- plums\n  - red ones\n  - blue ones\n    - deep blue\n- figs")
    assert (found["kind"], found["ordered"]) == ("list", False)
    assert [words(point) for point in found["points"]] == ["pears", "plums", "figs"]
    inner = found["points"][1]["inner"]
    assert [words(point) for point in inner["points"]] == ["red ones", "blue ones", "deep blue"] and not inner["ordered"]
    assert [point["inner"] for point in found["points"][::2]] == [None, None] and all(point["inner"] is None for point in inner["points"])


def test_a_numbered_list_starts_where_it_was_written_to_start():
    found = blocks("Two steps follow.\n3. Peel.\n4) Core.\n\n   Use a small knife.\n5. Slice.")
    assert found[0] == plain("Two steps follow.")
    assert (found[1]["ordered"], found[1]["start"], [words(point) for point in found[1]["points"]]) == (True, 3, ["Peel.", "Core.\n\nUse a small knife.", "Slice."])


def test_a_line_under_a_point_belongs_to_it_and_bullets_of_another_kind_start_a_new_list():
    found = blocks("- pears\n  from the\n  garden\n\n1. plums")
    assert [(block["ordered"], [words(point) for point in block["points"]]) for block in found] == [(False, ["pears\nfrom the\ngarden"]), (True, ["plums"])]


@pytest.mark.parametrize("line", ["-pears", "1.5 kilos", "*bold* start", "2026. A year", "+1 for pears", "1234567890. too long a number"])
def test_a_line_that_only_looks_like_a_point_is_none(line):
    assert [block["kind"] for block in blocks(line)] == ["text"]


def test_a_quote_holds_blocks_of_its_own():
    found = blocks("> Pears bake well.\n>\n> - and plums\n>> and figs\nAfter it.")
    assert [block["kind"] for block in found] == ["quote", "text"]
    inside = found[0]["blocks"]
    assert [block["kind"] for block in inside] == ["text", "list", "quote"] and words(inside[2]["blocks"][0]) == "and figs"


def test_quotes_nested_past_all_reason_stay_as_they_were_written():
    deep = ">" * 40 + " pear"
    found = blocks(deep)
    while found[0]["kind"] == "quote":
        found = found[0]["blocks"]
    assert found[0]["kind"] == "text" and words(found[0]).endswith("> pear")


def test_a_table_has_a_head_and_a_cell_in_each_row_for_every_column():
    found = blocks("Prices.\n| Fruit | Price |\n|:--|--:|\n| pear | `2` |\n| a \\| b | 3 | 4 |\nplum |\n\nDone.")
    assert [block["kind"] for block in found] == ["text", "table", "text"]
    table = found[1]
    assert [marked(cell) for cell in table["head"]] == [[("Fruit", "")], [("Price", "")]]
    assert [[marked(cell) for cell in row] for row in table["rows"]] == [
        [[("pear", "")], [("2", "c")]], [[("a | b", "")], [("3", "")], [("4", "")]], [[("plum", "")], []]]


@pytest.mark.parametrize("text", ["a | b\nc | d", "| a | b |\n| - |", "| a |\n|---x|", "a\n---|---"])
def test_lines_with_bars_and_no_line_of_dashes_that_fits_make_no_table(text):
    assert "table" not in [block["kind"] for block in blocks(text)]


@pytest.mark.parametrize("line", ["---", "***", "_ _ _", " - - - - "])
def test_a_line_of_dashes_or_stars_draws_a_rule(line):
    assert blocks(f"Pears.\n{line}\nPlums.") == [plain("Pears."), {"kind": "rule"}, plain("Plums.")]


# runs --------------------------------------------------------------------------------------
def test_runs_carry_the_marks_of_bold_italic_and_code():
    found = runs("A **ripe** pear, an *old* plum, a `fig`, ***both*** and __this__ or _that_.")
    assert marked(found) == [("A ", ""), ("ripe", "b"), (" pear, an ", ""), ("old", "i"), (" plum, a ", ""), ("fig", "c"), (", ", ""),
                             ("both", "bi"), (" and ", ""), ("this", "b"), (" or ", ""), ("that", "i"), (".", "")]


def test_marks_can_lie_inside_each_other():
    assert marked(runs("**ripe *and* `sweet`** pears")) == [("ripe ", "b"), ("and", "bi"), (" ", "b"), ("sweet", "bc"), (" pears", "")]


@pytest.mark.parametrize("text", ["2 * 3 * 4", "x**2 + y**2", "a*b*c", "snake_case_name", "*.py and *.js", "*args and **kwargs", "** not bold **",
                                  "**never closed", "a `tick alone", "****", "price_per_kilo * 2 _ 3", "f[0](x) and handlers[name](event)",
                                  "[pears] (plums)", "[]()", "<b>pear</b> &amp; <script>alert(1)</script>", "one\\two"])
def test_what_is_no_mark_stays_as_it_was_written(text):
    assert marked(runs(text)) == [(text, "")]


def test_code_keeps_what_would_be_a_mark_elsewhere():
    assert marked(runs("`**pear**` and `` a`b `` and ``` `` ```")) == [("**pear**", "c"), (" and ", ""), ("a`b", "c"), (" and ", ""), ("``", "c")]
    assert marked(runs("`one\ntwo`")) == [("one two", "c")]


def test_a_backslash_takes_the_meaning_from_the_sign_after_it():
    assert marked(runs(r"\*pear\* and \`plum\` and \[fig\](x) and 5 \\ 6")) == [("*pear* and `plum` and [fig](x) and 5 \\ 6", "")]


def test_a_link_reads_as_its_words_and_its_address_and_is_no_record_of_another_kind():
    assert marked(runs("See [the docs](https://docs.example/pears) first.")) == [("See the docs (https://docs.example/pears) first.", "")]
    assert marked(runs("A **[ripe](https://a.example)** one, ![a pear](pear.png).")) == [
        ("A ", ""), ("ripe (https://a.example)", "b"), (" one, a pear (pear.png).", "")]
    assert marked(runs("[*ripe* pears](/pears)")) == [("ripe", "i"), (" pears (/pears)", "")]


def test_a_link_whose_words_are_its_address_is_told_once():
    assert marked(runs("[https://a.example/x](https://a.example/x) and [](https://b.example)")) == [("https://a.example/x and https://b.example", "")]


# whatever it is given ------------------------------------------------------------------------
def leaves(value):
    if isinstance(value, dict):
        assert all(isinstance(name, str) for name in value)
        return [leaf for one in value.values() for leaf in leaves(one)]
    return [leaf for one in value for leaf in leaves(one)] if isinstance(value, list) else [value]


def test_text_without_marks_comes_back_letter_for_letter():
    rng = random.Random(7)
    for _ in range(200):
        paragraphs = [" ".join(rng.choice(["pear", "plum", "fig,", "and", "a", "ripe", "9", "né", "\u68a8"]) for _ in range(rng.randint(1, 12))) for _ in range(rng.randint(1, 4))]
        assert blocks("\n\n".join(paragraphs)) == [plain(one) for one in paragraphs]


SIGNS = ["*", "**", "_", "#", "# ", ">", "> ", "- ", "1. ", "|", "---", "[", "]", "(", ")", "!", "\\", "\n", "\n\n", "  ", "\t", " ", "<b>", "&", "\r", "\x00", "\u2028"]


def test_any_text_gives_records_of_plain_values():
    rng = random.Random(11)
    for _ in range(400):
        text = "".join(rng.choice([*SIGNS, "`", "```", "~~~", "pear"]) for _ in range(rng.randint(0, 60)))
        assert all(isinstance(leaf, (str, bool, int, type(None))) for leaf in leaves(blocks(text))), text


def test_no_word_is_lost_whatever_stands_around_it():
    """The one word that goes is the name of a language behind a fence, and no fence is in these texts."""
    rng = random.Random(13)
    for _ in range(600):
        count = rng.randint(1, 40)
        text = "".join(rng.choice(SIGNS) * rng.randint(1, 2) + f"word{place}." * rng.randint(0, 1) for place in range(count))
        kept = "".join(leaf for leaf in leaves(blocks(text)) if isinstance(leaf, str))
        assert [place for place in range(count) if f"word{place}." in text and f"word{place}." not in kept] == [], text


@pytest.mark.parametrize("text", [
    "*" * 200_000, "*a " * 70_000, "_a_ " * 50_000, "`" * 200_000, " ".join("`" * n for n in range(1, 600)), "[" * 200_000, "[a](" * 50_000,
    "![" * 100_000, "\\" * 200_000, ">" * 200_000, "> " * 100_000, "- " * 100_000, "1. " * 70_000, "|" * 200_000, "|a" * 100_000 + "\n" + "|-" * 100_000,
    "#" * 200_000, "# " + "#" * 200_000 + " x", " " * 200_000 + "x", "x" + " " * 200_000 + "|\n" + " " * 200_000 + "-", "pear" * 100_000,
    "- a\n" * 50_000, "> a\n" * 50_000, "```\n" * 50_000, "a\n\n" * 50_000, "**a** " * 40_000, "  - a\n" * 50_000, "| a | b |\n|---|---|\n" + "| 1 | 2 |\n" * 30_000])
def test_text_made_to_stall_the_reading_is_read_in_a_moment(text):
    began = time.perf_counter()
    blocks(text)
    assert time.perf_counter() - began < 20, "a reading that takes this long grows faster than its text"
