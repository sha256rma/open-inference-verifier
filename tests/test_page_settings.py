"""The Keys page. A key goes in, only its last four characters come out, and it can be replaced or forgotten."""
import logging
import re
import stat

import pytest

from oiv.home import Home
from studio_kit import page, part, start, words

# A key without a telling shape, so that masking could not hide a page that shows it.
KEY = "made-up-" + "0123456789" * 3 + "wxyz"
OTHER = "another-" + "9876543210" * 3 + "pqrs"


@pytest.fixture
def bare(tmp_path):
    return studio(tmp_path, "data")


def studio(root, data):
    """A studio that knows no session, with its data in a folder of the given name."""
    (root / "config.toml").write_text(f'[studio]\ncache = "{root}/cache"\ndata = "{root}/{data}"\n', encoding="utf-8")
    return start(root)


def home(client) -> Home:
    return client.app.state.studio.home


def save(client, key: str, name: str = "openrouter", **headers):
    return client.post("/settings", data={"name": name, "key": key}, headers=headers, follow_redirects=False)


def forget(client, name: str = "openrouter", **headers):
    return client.post("/settings/forget", data={"name": name}, headers=headers, follow_redirects=False)


def card(text: str) -> str:
    return part(text, "OpenRouter")


def says(text: str, name: str = "OpenRouter") -> str:
    """What one section of the page says. The end of its own tag may still hang on it."""
    return words(part(text, name)).removesuffix(" </section")


def field(text: str) -> str | None:
    """The field a key is typed into, or None when there is none."""
    found = re.search(r'<input type="password" name="key"[^>]*>', card(text))
    return found and found[0]


def test_without_a_key_there_is_a_field_for_one(bare):
    text = page(bare, "/settings")
    assert says(text) == "OpenRouter Needed to ask hosts questions and to build references through the router. API key Save"
    assert field(text) and " value=" not in field(text) and 'autocomplete="off"' in field(text)
    assert re.search(r'<form method="post" action="/settings">', card(text))


def test_a_saved_key_shows_its_end_and_nothing_more(bare):
    answer = save(bare, f"  {KEY}\n")
    assert answer.status_code == 303 and answer.headers["location"] == "/settings"
    kept = home(bare).path / "keys" / "openrouter"
    assert kept.read_text(encoding="utf-8").strip() == KEY and stat.S_IMODE(kept.stat().st_mode) == 0o600
    text = page(bare, "/settings")
    assert says(text).endswith("Saved, ends in wxyz Replace Forget") and field(text) is None


def test_a_key_is_on_no_page_in_no_header_and_in_no_log(bare, caplog):
    caplog.set_level(logging.DEBUG)
    answers = [save(bare, KEY), save(bare, f"{KEY} {KEY}"), forget(bare, "nothing")]
    answers += [bare.get(path) for path in ("/", "/settings", "/settings?replace=openrouter", "/reports", "/mechanisms")]
    said = [*(answer.text for answer in answers), *(str(answer.headers) for answer in answers), caplog.text]
    assert not [text for text in said if KEY[:-4] in text or KEY[-5:] in text]


def test_a_short_key_shows_no_end(bare):
    save(bare, "abc-9z7q")
    text = page(bare, "/settings")
    assert says(text).endswith("Saved Replace Forget") and "9z7q" not in text


@pytest.mark.parametrize("bad, said", [("", "The key is empty."), ("   ", "The key is empty."),
                                       ("two words", "That does not look like an API key. A key is one word without spaces."),
                                       ("<script>alert(1)</script> x", "That does not look like an API key. A key is one word without spaces."),
                                       ("x" * 5000, "That does not look like an API key. A key is one word without spaces.")])
def test_what_cannot_be_a_key_is_said_beside_the_field(bare, bad, said):
    answer = save(bare, bad)
    assert answer.status_code == 400 and said in says(answer.text) and 'role="alert"' in card(answer.text)
    assert field(answer.text) and " value=" not in field(answer.text) and "aria-describedby=" in field(answer.text)
    assert not bad.strip() or bad not in answer.text
    assert not home(bare).has_key("openrouter")


def test_a_key_can_be_replaced(bare):
    save(bare, KEY)
    assert 'href="/settings?replace=openrouter"' in card(page(bare, "/settings"))
    text = page(bare, "/settings?replace=openrouter")
    assert field(text) and re.search(r'<a class="button" href="/settings">Cancel</a>', card(text)) and "Forget" not in says(text)
    save(bare, OTHER)
    assert home(bare).key("openrouter") == OTHER and "Saved, ends in pqrs" in words(page(bare, "/settings"))


def test_a_replacement_that_is_refused_leaves_the_old_key(bare):
    save(bare, KEY)
    answer = save(bare, "two words")
    assert answer.status_code == 400 and field(answer.text) and "Cancel" in says(answer.text)
    assert home(bare).key("openrouter") == KEY and "ends in wxyz" in words(page(bare, "/settings"))


def test_there_is_nothing_to_replace_before_there_is_a_key(bare):
    said = says(page(bare, "/settings?replace=openrouter"))
    assert "Cancel" not in said and said.endswith("API key Save")


def test_a_key_can_be_forgotten(bare):
    save(bare, KEY)
    assert re.search(r'<form method="post" action="/settings/forget" data-sure="[^"]+\?[^"]*">', card(page(bare, "/settings")))
    for _ in range(2):  # a second press does no harm
        answer = forget(bare)
        assert answer.status_code == 303 and answer.headers["location"] == "/settings"
    assert not (home(bare).path / "keys" / "openrouter").exists() and field(page(bare, "/settings"))


def test_a_folder_that_cannot_be_written_is_said_beside_the_field(bare, tmp_path):
    (tmp_path / "data").write_text("this is a file and no folder", encoding="utf-8")
    answer = save(bare, KEY)
    said = says(answer.text)
    assert answer.status_code == 400 and "could not be written" in said and str(tmp_path / "data") in said and KEY not in answer.text


def test_a_key_that_cannot_be_removed_is_said_in_place(bare, monkeypatch):
    save(bare, KEY)

    def refused(*_):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(Home, "forget_key", refused)
    answer = forget(bare)
    assert answer.status_code == 400 and "The key could not be removed (Permission denied)." in says(answer.text)


@pytest.mark.parametrize("name", ["", "nothing", "../settings.json", "<script>"])
def test_a_key_nobody_needs_is_not_kept(bare, name):
    for answer in (save(bare, KEY, name), forget(bare, name)):
        assert answer.status_code == 404 and "No key with that address" in words(answer.text) and re.search(r'<a class="button" href="/settings">', answer.text)
    assert not home(bare).path.exists()


def test_only_a_page_of_this_studio_can_change_a_key(bare):
    save(bare, KEY)
    for headers in ({"origin": "https://elsewhere.example"}, {"sec-fetch-site": "cross-site"}):
        assert save(bare, OTHER, **headers).status_code == 403 and forget(bare, **headers).status_code == 403
    assert bare.get("/settings/forget").status_code in (404, 405)
    assert home(bare).key("openrouter") == KEY


def test_the_page_says_where_things_are_kept(bare, tmp_path):
    text = page(bare, "/settings")
    config, data = str((tmp_path / "config.toml").resolve()), str(tmp_path / "data")
    assert f"Kept in {data}. Only the studio on this machine reads them." in words(text)
    box = part(text, "Where things are kept")
    assert says(text, "Where things are kept") == f"Where things are kept Config file {config} Data folder {data}"
    assert f'data-copy="{config}"' in box and f'data-copy="{data}"' in box


def test_the_name_of_a_folder_stays_text(tmp_path):
    text = page(studio(tmp_path, "a & b <i>"), "/settings")
    assert "a &amp; b &lt;i&gt;" in text and "<i>" not in text


def test_the_page_keeps_to_the_rules_of_the_studio(bare):
    texts = [page(bare, "/settings"), save(bare, "").text]
    save(bare, KEY)
    for text in (*texts, page(bare, "/settings"), page(bare, "/settings?replace=openrouter")):
        assert not re.search(r"<script(?![^>]* src=)|<style|\sstyle=|\son[a-z]+=", text)
        assert "\u2014" not in text and "\u2013" not in text and "!" not in words(text)
        assert 'aria-current="page" title="Keys"' in text and text.count("<h1") == 1
