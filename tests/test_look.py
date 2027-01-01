"""The look of the studio. Ink on paper, with color only where the scale is."""
import re
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parent.parent / "src" / "oiv" / "studio" / "static"
SHEETS = sorted(STATIC.glob("*.css"))
SHARED = (STATIC / "studio.css").read_text(encoding="utf-8")
POLES = ("--toward-match", "--toward-differ")


def rules(text: str) -> list[tuple[str, str]]:
    """Each rule of a stylesheet as what it selects and what it sets, with the comments taken out."""
    return re.findall(r"([^{}]+)\{([^{}]*)\}", re.sub(r"(?s)/\*.*?\*/", "", text))


def test_there_is_a_stylesheet_for_every_page_that_has_one():
    assert {sheet.name for sheet in SHEETS} >= {"studio.css", "sessions.css", "reports.css", "attack.css", "mechanisms.css", "live.css", "settings.css"}


@pytest.mark.parametrize("sheet", SHEETS, ids=lambda sheet: sheet.name)
def test_every_name_a_stylesheet_uses_is_defined(sheet):
    text = sheet.read_text(encoding="utf-8")
    known = set(re.findall(r"(--[a-z0-9-]+)\s*:", SHARED + text))
    assert sorted(set(re.findall(r"var\((--[a-z0-9-]+)", text)) - known) == []


@pytest.mark.parametrize("sheet", SHEETS, ids=lambda sheet: sheet.name)
def test_nothing_glows_fades_or_casts_a_shadow(sheet):
    text = sheet.read_text(encoding="utf-8")
    assert not re.search(r"gradient\(|box-shadow|text-shadow|backdrop-filter|filter:\s*blur", text)


@pytest.mark.parametrize("sheet", SHEETS, ids=lambda sheet: sheet.name)
def test_colors_have_names_and_live_in_one_place(sheet):
    """A page's stylesheet names its colors. Only the shared one says what they are."""
    text = re.sub(r"(?s)/\*.*?\*/", "", sheet.read_text(encoding="utf-8"))
    if sheet.name == "studio.css":
        text = "".join(line for line in text.splitlines(keepends=True) if not re.match(r"\s*--[a-z0-9-]+:", line))
    assert re.findall(r"#[0-9a-fA-F]{3,8}\b|rgba?\(", re.sub(r"@media print \{.*", "", text, flags=re.S)) == []


@pytest.mark.parametrize("sheet", SHEETS, ids=lambda sheet: sheet.name)
def test_words_never_wear_the_colors_of_the_scale(sheet):
    """The two colors mark a side of the scale. A word in one of them would be read as a verdict, and it is harder to read."""
    worn = [(selects.strip(), found[0]) for selects, sets in rules(sheet.read_text(encoding="utf-8"))
            for found in [re.search(r"(?<![-a-z])color:\s*var\((--toward-[a-z]+)\)", sets)] if found]
    assert worn == []


def test_the_two_colors_of_the_scale_are_the_only_ones():
    named = dict(re.findall(r"(--[a-z0-9-]+):\s*([^;]+);", SHARED))
    assert named["--toward-match"] == "light-dark(#257de0, #338ced)" and named["--toward-differ"] == "light-dark(#f47230, #e76624)"
    hues = {name for name, value in named.items() for color in re.findall(r"#([0-9a-fA-F]{6})", value)
            if max(int(color[i:i + 2], 16) for i in (0, 2, 4)) - min(int(color[i:i + 2], 16) for i in (0, 2, 4)) > 40}
    pictures = {name for name in named if name.startswith("--pic-")}
    assert hues - pictures == {*POLES, "--trouble"}, "everything else is a gray"


def test_only_pictures_and_what_shows_a_sample_wear_the_colors_of_pictures():
    worn = {(sheet.name, selects.strip()) for sheet in SHEETS for selects, sets in rules(sheet.read_text(encoding="utf-8")) if "var(--pic-" in sets}
    for name, selects in worn:
        assert name in ("samples.css", "pick.css") and all(re.match(r"\.(pic|picture|print|shot|experimental)\b", one.strip()) for one in selects.split(",")), (name, selects)


def test_a_button_of_the_browser_is_ink_like_everything_that_is_no_side_of_the_scale():
    """A browser paints a radio button, a tick box and a slider in a color of its own unless it is told one."""
    inked = {kind for selects, sets in rules(SHARED) if "accent-color: var(--ink)" in sets for kind in re.findall(r'input\[type="(\w+)"\]', selects)}
    assert inked >= {"radio", "checkbox", "range"}


def test_the_system_decides_between_light_and_dark_until_somebody_chooses():
    assert re.search(r":root \{\s*color-scheme: light dark;", SHARED)
    assert '[data-theme="light"] { color-scheme: light; }' in SHARED and '[data-theme="dark"] { color-scheme: dark; }' in SHARED


def test_every_file_a_stylesheet_asks_for_is_there():
    for sheet in SHEETS:
        for name in re.findall(r'url\("([^"]+)"\)', sheet.read_text(encoding="utf-8")):
            assert (STATIC / name).is_file(), (sheet.name, name)


def test_the_typeface_is_bundled_and_the_one_for_numbers_that_identify_is_its_own():
    faces = re.findall(r'@font-face \{ font-family: "([^"]+)"; font-weight: (\d+);', SHARED)
    assert faces == [("Atkinson Hyperlegible Next", "400"), ("Atkinson Hyperlegible Next", "600"), ("Atkinson Hyperlegible Next", "700"),
                     ("Atkinson Hyperlegible Mono", "400"), ("Atkinson Hyperlegible Mono", "700")]
    weights = {weight for sheet in SHEETS for weight in re.findall(r"font-weight:\s*(\d+)", sheet.read_text(encoding="utf-8"))}
    assert weights <= {"400", "600", "700"}, "a weight that is not bundled is drawn by the browser, and badly"


def test_the_card_beside_the_panels_of_guardrails_keeps_its_own_height():
    """The panels can grow long. A card that stretched with them would be a tall empty box."""
    sets = {selects.strip(): sets for selects, sets in rules((STATIC / "live.css").read_text(encoding="utf-8"))}
    assert re.search(r"align-self:\s*start", sets[".program"])
