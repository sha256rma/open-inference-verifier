"""The Authenticate page: samples as pictures on a sheet, and the mechanisms listed beside them."""
import re

import pytest

from oiv import catalog, samples
from oiv.samples import Sets
from studio_kit import page, part, words
from test_page_sessions import MODEL, shots, world  # noqa: F401


@pytest.fixture
def made(world):  # noqa: F811
    client, ids, _ = world
    picked = list(shots(page(client, f"/sessions/{ids['ses_bake']}")))
    client.post(f"/sessions/{ids['ses_bake']}/authenticate", data={"sample": picked}, follow_redirects=False)
    (kept,) = Sets(client.app.state.studio.home).all()
    return client, kept, ids


def test_before_the_first_one_the_page_says_what_to_do(world):  # noqa: F811
    client, *_ = world
    said = page(client, "/authenticate")
    assert "Nothing to authenticate yet" in words(said) and 'href="/">Open Sessions' in said and "Verification mechanisms" not in words(said)


def test_every_sample_is_a_picture_and_none_of_its_words_is_on_the_page(made):
    client, kept, _ = made
    said = page(client, f"/authenticate/{kept.id}")
    sheet = part(said, "Samples")
    assert len(re.findall(r'<li data-key="[^"]+" data-fits="[^"]+"><button', sheet)) == 10 and "Fix the pie" in words(sheet) and "Claims to be model-x" in words(sheet)
    for word in ("pytest", "water", "oven.py", "recipe", "wet"):
        assert word not in sheet, word
    assert re.findall(r"<p>(Tool call|Code|After an edit|After an error|Long response|Short response|Thinking)</p>", sheet) == [
        "Thinking", "Tool call", "Tool call", "Code", "After an edit", "After an error", "Code", "After an edit", "Long response", "Short response"]


def test_the_mechanisms_stand_under_who_can_run_them(made):
    client, kept, _ = made
    said = part(page(client, f"/authenticate/{kept.id}"), "Verification mechanisms")
    assert re.findall(r'data-where="(\w+)" aria-label="([^"]+)"', said) == [("here", "On this computer"), ("key", "With your key"), ("expert", "Needs an expert")]
    assert "Nothing runs yet." in words(said) and "<button" not in said.split('class="forget"')[0]  # nothing to press that would do nothing
    assert re.findall(r'data-reads="([^"]+)" data-key="([^"]+)"', said) == [(" ".join(one.reads), one.id) for one in catalog.CATALOG]
    assert "Tool habits Compares its tools and inputs with the real model’s. Reads 7 of 10" in words(said) and "GPU replay" in words(said)


def test_the_list_of_mechanisms_holds_together():
    assert len({one.id for one in catalog.CATALOG}) == len(catalog.CATALOG) and {one.where for one in catalog.CATALOG} == {where for where, *_ in catalog.GROUPS}
    for one in catalog.CATALOG:
        assert one.reads and set(one.reads) <= set(samples.FRAMES) and one.what.endswith(".") and len(one.what) <= 54, one.id


def test_the_newest_one_opens_first_and_the_list_shows_them_all(made):
    client, kept, _ = made
    assert client.get("/authenticate", follow_redirects=False).headers["location"] == f"/authenticate/{kept.id}"
    said = part(page(client, f"/authenticate/{kept.id}"), "Authentications")
    assert "Fix the pie" in words(said) and "model-x, 10 samples" in words(said) and said.count('class="picture"') == 4 and 'aria-current="page"' in said


def test_a_sample_opens_from_its_copy_even_when_the_session_is_gone(made):
    client, kept, _ = made
    said = words(page(client, f"/authenticate/{kept.id}/samples/5"))
    assert "The error" in said and "test_pie.py" in said and "Pick this sample" not in said
    assert page(client, f"/authenticate/{kept.id}/samples/10", 404) and page(client, f"/authenticate/{kept.id}/samples/x", 404) and page(client, "/authenticate/none/samples/0", 404)


def test_an_experimental_one_says_so(world):  # noqa: F811
    client, ids, _ = world
    picked = list(shots(page(client, f"/sessions/{ids['ses_talk']}")))[:10]
    answer = client.post(f"/sessions/{ids['ses_talk']}/authenticate", data={"sample": picked}, follow_redirects=True)
    assert "Experimental. OIV knows coding sessions best." in words(answer.text) and "Experimental" in words(part(answer.text, "Authentications"))


def test_a_key_that_is_missing_is_named_where_it_is_needed(made):
    client, kept, _ = made
    assert '<a href="/settings">Add a key</a>' in page(client, f"/authenticate/{kept.id}")
    client.app.state.studio.home.save_key("openrouter", "sk-or-v1-" + "a" * 64)
    assert "Add a key" not in page(client, f"/authenticate/{kept.id}")


def test_an_authentication_can_be_deleted(made):
    client, kept, _ = made
    assert client.post(f"/authenticate/{kept.id}/forget", follow_redirects=False).headers["location"] == "/authenticate"
    assert Sets(client.app.state.studio.home).all() == [] and page(client, f"/authenticate/{kept.id}", 404)


def test_the_page_is_there_for_everybody_and_names_no_trusted_source(made):
    client, kept, ids = made
    for path in ("/", f"/sessions/{ids['ses_bake']}", f"/authenticate/{kept.id}"):
        said = words(page(client, path))
        assert "Example Lab" not in said and "Trusted source" not in said and "Reference" not in said, path
    assert MODEL.split("/")[1] in page(client, f"/authenticate/{kept.id}")
