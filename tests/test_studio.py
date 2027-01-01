"""The frame around every page. Who may ask for what, what a browser may do with an answer, and how the files are
read, read again while the studio runs, and told about when they cannot be read."""
import html
import inspect
import os
import re
import shutil
import sqlite3
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from conftest import AUDIT_RULES, build_audit_world, line, press, write_jsonl
from oiv import pipeline, store as store_module
from oiv.store import CacheError, Store
from oiv.studio import core
from oiv.studio.app import POLICY, create_app
from studio_kit import ALL, page, session_id, start, words

PLACES = ["/", "/authenticate", "/live", "/reports", "/settings"]
ADMIN = ["/requests", "/mechanisms", "/attack"]  # the owner's pages, last in the sidebar under a divider


@pytest.fixture(scope="module")
def studio(tmp_path_factory):
    """A studio of the admin in which nobody pressed anything. No test may press a button in it or change its files."""
    return start(build_audit_world(tmp_path_factory.mktemp("studio")), admin=True)


@pytest.fixture
def small(world):
    """A small folder of two past sessions with its config, for tests that change or break a file. The admin uses it."""
    (world / "rules.toml").write_text(AUDIT_RULES, encoding="utf-8")
    (world / "config.toml").write_text(
        f'[studio]\nadmin = true\nrules = "{world}/rules.toml"\ncache = "{world}/cache"\ndata = "{world}/made"\n\n[[source]]\nname = "past"\n'
        f'runs = "{world}/runs"\nquestions = "{world}/questions.json"\nroutes = "{world}/routes.json"\nmodel = "model-x"\n', encoding="utf-8")
    return world


def until(holds, seconds=60.0):
    end = time.monotonic() + seconds
    while not holds():
        assert time.monotonic() < end, "this did not come about in time"
        time.sleep(0.01)


def listed(client) -> int:
    return page(client, ALL).count('<a class="card"')


def some_pages(client) -> list[str]:
    """An address of each kind of page about sessions and mechanisms."""
    chosen, own = session_id(client, "audit1", "fp8_other2"), session_id(client, "ref", "wl_node_maker")
    return ["/", "/?from=routstr", f"/sessions/{chosen}/verify", f"/sessions/{own}/verify", f"/sessions/{session_id(client, None, 'gamma')}/verify",
            f"/sessions/{chosen}/questions/t1-fruit", f"/sessions/{chosen}/questions/t3-rivers", f"/sessions/{chosen}/turns/0",
            "/mechanisms", "/mechanisms?tab=references", "/mechanisms/references/model-x.maker"]


# the frame ------------------------------------------------------------------------------
def test_no_page_and_no_button_holds_up_the_calls_that_pass_through_at_the_same_time(studio):
    """What is answered on the server's own loop stops every other answer while it works. Pages read files and ask the router."""
    slow = [route.path for route in studio.app.routes if inspect.iscoroutinefunction(getattr(route, "endpoint", None))]
    assert slow == []


def plain(small):
    """A studio over the small folder for somebody who is no admin."""
    config = small / "config.toml"
    config.write_text(config.read_text(encoding="utf-8").replace("admin = true\n", ""), encoding="utf-8")
    return start(small)


def test_the_sidebar_holds_every_place_and_marks_the_one_that_is_open(small):
    side = lambda text: re.search(r'(?s)<nav class="side".*?</nav>', text)[0]
    studio = plain(small)
    some = session_id(studio, "audit1", "wl_node-a_alpha")
    for path, marked in (("/", "/"), (f"/sessions/{some}/verify", "/"), (f"/sessions/{some}/turns/0", "/"), ("/reports", "/reports")):
        links = re.findall(r'<a href="([^"]+)"( aria-current="page")?', side(page(studio, path)))
        assert [address for address, _ in links] == PLACES and [address for address, mark in links if mark] == [marked], path
    assert "aria-current" not in side(page(studio, "/nowhere", 404))
    assert 'aria-label="Admin"' not in side(page(studio, ALL))


def test_the_admin_sees_the_owners_pages_last_in_the_sidebar_under_a_divider(small):
    side = lambda text: re.search(r'(?s)<nav class="side".*?</nav>', text)[0]
    client = start(small, admin=True)
    for path, marked in (("/", "/"), ("/requests", "/requests"), ("/mechanisms", "/mechanisms"), ("/attack", "/attack")):
        text = side(page(client, path))
        links = re.findall(r'<a href="([^"]+)"( aria-current="page")?', text)
        assert [address for address, _ in links] == PLACES + ADMIN and [address for address, mark in links if mark] == [marked], path
    admin = re.search(r'(?s)<ul class="side-admin" aria-label="Admin">(.*?)</ul>\s*</nav>', text)
    assert admin and re.findall(r'href="([^"]+)"', admin[1]) == ADMIN, "the owner's pages form the last list"
    assert "<h" not in admin[1] and words(admin[1]) == "Requests Verification mechanisms Attack"
    assert "M12 3.5 5 6v5.5" in admin[1] and 'r="4.2"' in admin[1], "they keep their icons"
    css = (Path(core.__file__).parent / "static" / "studio.css").read_text(encoding="utf-8")
    rule = re.search(r"\.side-admin \{([^}]*)\}", css)
    assert rule and "border-top" in rule[1], "a divider stands over the owner's pages"
    assert not re.search(r"\.side-folded[^{]*\.side-admin[^{]*\{[^}]*(display: none|border)", css), "the folded sidebar keeps the divider"


def test_the_test_studio_runs_as_admin_only_when_asked(small):
    assert plain(small).app.state.studio.admin() is False
    assert start(small, admin=True).app.state.studio.admin() is True
    assert start(small).app.state.studio.admin() is True, "the config keeps the switch"


def test_the_theme_and_the_folds_come_from_cookies(studio):
    dressed = lambda cookie: studio.get("/", headers={"cookie": cookie}).text
    assert 'data-theme="dark"' in dressed("oiv-theme=dark") and 'data-theme="light"' in dressed("oiv-theme=light")
    assert "data-theme=" not in dressed("") and '<meta name="color-scheme" content="light dark">' in dressed(""), "the system decides until somebody chooses"
    folded = dressed("oiv-folded=side.list")
    assert 'class="side-folded"' in folded and "list-folded" in folded and "check-folded" not in folded


@pytest.mark.parametrize("cookie", [
    'oiv-theme="><script>alert(1)</script>; oiv-folded=<b>.side', "oiv-folded=" + "." * 3000, "oiv-theme; =; ;;", "oiv-folded=\u00e9\u00ff.list"])
def test_nonsense_in_a_cookie_changes_nothing_and_is_never_repeated(studio, cookie):
    answer = studio.get("/", headers={"cookie": cookie.encode("latin-1")})
    assert answer.status_code == 200 and "data-theme=" not in answer.text and "alert(1)" not in answer.text and "<b>" not in answer.text


def test_an_address_that_leads_nowhere_is_told_inside_the_frame(studio):
    some = session_id(studio, "audit1", "wl_node_same0")
    paths = {"/nowhere": "page", "/rules": "page", "/progress": "page", "/sessions/nope": "session", "/sessions/nope/turns/0": "session",
             f"/sessions/{some}/turns/42": "response", f"/sessions/{some}/turns/-1": "response", f"/sessions/{some}/turns/abc": "response",
             f"/sessions/{some}/turns/{'9' * 5000}": "response"}
    for path, what in paths.items():
        text = page(studio, path, 404)
        assert f"No {what} with that address" in text and '<nav class="side"' in text and '<a class="card"' not in text, path[:60]


# what every answer keeps to ---------------------------------------------------------------
def test_pages_load_nothing_from_elsewhere_and_hold_no_script_or_style_of_their_own(studio):
    for path in some_pages(studio):
        answer = studio.get(path)
        policy = answer.headers["content-security-policy"]
        assert answer.status_code == 200 and "default-src 'self'" in policy and "unsafe" not in policy, path
        assert answer.headers["cache-control"] == "no-store" and answer.headers["x-content-type-options"] == "nosniff", path
        for address in re.findall(r'(?:src|href|action)="([^"]+)"', answer.text):
            assert address.startswith(("/", "#", "?")) and not address.startswith("//"), (path, address)
        # The policy lets no style and no script stand in the page itself, so neither would do anything there.
        assert not re.search(r'<[^>]+ (?:style|on[a-z]+)=|<style|<script(?! src="/static/)', answer.text), path


def test_styles_and_scripts_are_asked_for_again_each_time_so_a_newer_copy_shows_at_once(studio):
    """Without this a browser may go on using the files of an older version for hours after an upgrade."""
    found = {file for path in ("/", "/mechanisms") for file in re.findall(r'"(/static/[^"?]+\.(?:css|js))\?v=', page(studio, path))}
    assert {"/static/studio.css", "/static/studio.js", "/static/sessions.css"} <= found
    for path in found:
        first = studio.get(path)
        assert first.status_code == 200 and first.headers["cache-control"] == "no-cache", path
        again = studio.get(path, headers={"If-None-Match": first.headers["etag"]})
        assert again.status_code == 304 and again.headers["cache-control"] == "no-cache", path


def test_every_picture_the_styles_name_is_there(studio):
    for sheet in sorted((core.HERE / "static").glob("*.css")):
        for named in re.findall(r'url\("?([^")]+)"?\)', sheet.read_text(encoding="utf-8")):
            assert studio.get(named if named.startswith("/") else f"/static/{named}").status_code == 200, (sheet.name, named)


def test_a_page_names_the_version_of_the_studio_so_an_open_tab_can_tell_when_a_newer_one_answers(small, tmp_path, monkeypatch):
    """A tab opens pages in place, so it would show the pages of a newer studio with the styles and the script of the old one."""
    def version() -> str:
        (one,) = set(re.findall(r'"/static/[^"]+\?v=(\w+)"', page(start(small), "/")))  # every file is asked for with the same one
        return one

    first = version()
    assert version() == first
    for changed in ("static/studio.css", "static/sessions.css", "static/studio.js", "templates/question.html"):
        newer = tmp_path / changed.replace("/", "-")
        shutil.copytree(core.HERE, newer, ignore=shutil.ignore_patterns("__pycache__", "fonts"))
        with (newer / changed).open("a", encoding="utf-8") as file:
            file.write("\n")
        with monkeypatch.context() as patched:
            patched.setattr(core, "HERE", newer)
            assert version() != first, changed
    assert version() == first


def test_health_is_told_in_json(studio):
    assert studio.get("/healthz").json() == {"ok": True}


# who may ask ------------------------------------------------------------------------------
def test_a_head_request_is_answered_like_the_page_without_its_body(studio):
    for path in ("/", "/mechanisms", f"/sessions/{session_id(studio, 'audit1', 'fp8_other2')}/verify", "/healthz", "/static/studio.css"):
        page, bare = studio.get(path), studio.head(path)
        assert (bare.status_code, bare.content, bare.headers["content-type"]) == (200, b"", page.headers["content-type"]), path
    assert studio.head("/no/such/page").status_code == 404


def test_a_request_addressed_to_another_host_is_refused(studio):
    for path in ("/", "/healthz", "/static/studio.css"):
        assert studio.get(path, headers={"host": "evil.example"}).status_code == 400, path


@pytest.mark.parametrize("host", ["testserver/x", "testserver:80/x", "testserver?x", "testserver#x", "x@testserver", "127.0.0.1:8740/a"])
def test_a_host_header_that_holds_more_than_a_host_and_port_is_refused(studio, host):
    assert studio.get("/", headers={"host": host}).status_code == 400


@pytest.mark.parametrize("headers", [{"origin": "http://evil.example"}, {"sec-fetch-site": "cross-site"}, {"sec-fetch-site": "same-site"},
                                     {"origin": "null"}, {"origin": "http://testserver", "sec-fetch-site": "cross-site"}])
def test_only_this_studios_own_pages_may_change_anything(studio, headers):
    """A page of another site can make a browser send a form here. It never gets as far as a page of the studio."""
    held = studio.app.state.studio
    assert press(studio, session_id(studio, "audit1", "fp8_other2"), **headers).status_code == 403
    for path, sent in (("/mechanisms/trust", {"source": "own"}), ("/mechanisms/text-audit/switch", {}), ("/nowhere", {})):
        assert studio.post(path, data=sent, headers=headers, follow_redirects=False).status_code == 403, path
    assert held.jobs.busy() == [] and held.reports.all() == [] and held.home.settings() == {} and not held.home.path.exists()


def test_a_refusal_is_held_to_the_same_policy_as_a_page(studio):
    foreign, sent = studio.get("/", headers={"host": "evil.example"}), studio.post("/mechanisms/trust", headers={"origin": "http://evil.example"})
    rebound = studio.post("/mechanisms/trust", headers={"origin": "http://evil.example", "host": "evil.example"})
    assert (foreign.status_code, sent.status_code, rebound.status_code) == (400, 403, 400)
    for answer in (foreign, sent, rebound):
        assert answer.headers["content-security-policy"] == POLICY and answer.headers["x-content-type-options"] == "nosniff"
        assert answer.headers["cache-control"] == "no-store"


def test_a_form_that_is_far_too_long_or_makes_no_sense_presses_nothing(small):
    client = start(small)
    alpha = session_id(client, "audit1", "wl_node-a_alpha")
    for sent in (b"mechanism=" + b"x" * 3_000_000, b"\xff\xfe=%zz&&&=", b"mechanism=%00&mechanism=%F0%9F"):
        answer = client.post(f"/sessions/{alpha}/verify", content=sent, follow_redirects=False)
        assert answer.status_code == 303 and answer.headers["location"] == f"/sessions/{alpha}/verify", sent[:20]
    assert client.app.state.studio.reports.all() == []


# reading the files --------------------------------------------------------------------------
def test_before_the_sessions_are_read_every_page_says_so_and_asks_again(small):
    client = start(small, background=None)
    for path in ("/", "/sessions/any", "/sessions/any/turns/0", "/mechanisms"):
        text = page(client, path)
        assert "Reading your sessions" in words(text) and "data-live" in text and '<a class="card"' not in text, path
    waiting = press(client, "any")
    assert waiting.status_code == 200 and "Reading your sessions" in waiting.text
    piece = client.get("/sessions/any/questions/t1-fruit")
    assert piece.status_code == 404 and "<html" not in piece.text
    client.app.state.studio.open()
    assert listed(client) == 2 and "data-live" not in page(client, ALL)


def test_a_config_without_sessions_says_what_to_do_and_names_the_file(tmp_path, monkeypatch):
    """A studio is started from one folder and its pages are read from anywhere, so the file is named in full."""
    (tmp_path / "elsewhere").mkdir()
    (tmp_path / "config.toml").write_text(f'[studio]\ncache = "{tmp_path}/cache"\ndata = "{tmp_path}/made"\n', encoding="utf-8")
    monkeypatch.chdir(tmp_path / "elsewhere")
    client = TestClient(create_app(Path("../config.toml"), background=False, allowed_hosts=["testserver"]))
    said = words(page(client, ALL))
    assert "No sessions yet" in said and str(tmp_path.resolve() / "config.toml") in said and ".." not in said
    monkeypatch.chdir(tmp_path.parent)
    assert "No sessions yet" in words(page(client, ALL))


def test_the_example_config_works_as_it_stands(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))  # nothing of the reader's own machine is looked at
    (tmp_path / "config.toml").write_text((Path(__file__).parents[1] / "config.example.toml").read_text(encoding="utf-8"), encoding="utf-8")
    client = start(tmp_path, admin=True)
    assert "Send a message to an open model in OpenCode" in words(page(client, ALL))
    assert "You have built no mechanism yet" in words(page(client, "/mechanisms"))


def test_a_request_is_answered_from_one_read_of_the_files_from_start_to_end(studio, monkeypatch):
    """The thread that reads the files again can swap the sessions while a page is made."""
    shared, reads, workspace = studio.app.state.studio, [], studio.app.state.studio.workspace
    some = session_id(studio, "audit1", "wl_node_same0")

    def swapped(self):
        reads.append(1)
        return workspace if len(reads) == 1 else None

    monkeypatch.setattr(type(shared), "workspace", property(swapped, lambda self, value: None), raising=False)
    for path in ("/", f"/sessions/{some}/verify", f"/sessions/{some}/turns/0", f"/sessions/{some}/questions/t1-fruit", "/mechanisms"):
        reads.clear()
        answer = studio.get(path)
        assert answer.status_code == 200 and "Reading your sessions" not in answer.text and reads, path


def later(path):
    """Moves a folder's time on, as any change in it does. Two changes within one tick of the clock would leave it alone."""
    status = path.stat()
    os.utime(path, ns=(status.st_atime_ns, status.st_mtime_ns + 1_000_000))


@pytest.mark.parametrize("place, tag", [("", None), ("audit1", "audit1"), ("late", "late")])
def test_a_run_file_that_is_added_or_removed_shows_on_the_next_page(small, place, tag):
    client, runs = start(small), small / "runs"
    first = client.app.state.studio.workspace
    assert listed(client) == 2 and client.app.state.studio.workspace is first  # nothing changed, so nothing is read again
    added = runs / place / "wl_new.jsonl"
    write_jsonl(added, [line("t1-fruit", "Pear", ts=9000.0, provider="Newcomer")])
    later(added.parent), later(runs)
    assert listed(client) == 3 and "Newcomer" in page(client, ALL)
    new = session_id(client, tag, "wl_new")
    assert "Newcomer" in page(client, f"/sessions/{new}/verify")
    added.unlink()
    later(added.parent)
    assert "No session with that address" in page(client, f"/sessions/{new}/verify", 404) and listed(client) == 2


def test_a_runs_folder_that_does_not_exist_yet_is_read_once_it_does(small):
    (small / "runs").rename(small / "away")
    client = start(small)
    assert listed(client) == 0
    (small / "away").rename(small / "runs")
    assert listed(client) == 2


def newcomer(small):
    write_jsonl(small / "runs" / "late" / "wl_new.jsonl", [line("t1-fruit", "Pear", ts=9000.0, provider="Newcomer")])


def reading_on_a_thread(small):
    client = start(small, background=True)
    until(lambda: client.app.state.studio.state == "ready")
    return client


def test_a_change_shows_on_the_very_next_page_of_a_studio_that_reads_on_a_thread(small, monkeypatch):
    monkeypatch.setattr(core, "PATIENCE", 60.0)
    client = reading_on_a_thread(small)
    assert "Newcomer" not in page(client, ALL)
    newcomer(small)
    assert "Newcomer" in page(client, ALL)  # one reload is enough


def test_a_page_does_not_wait_long_for_files_that_take_long_to_read(small, monkeypatch):
    client = reading_on_a_thread(small)
    let, read = threading.Event(), pipeline.READERS["probe-runs"]

    def slow(*given):
        assert let.wait(60)
        return read(*given)

    monkeypatch.setitem(pipeline.READERS, "probe-runs", slow)
    monkeypatch.setattr(core, "PATIENCE", 0.05)
    newcomer(small)
    began = time.monotonic()
    text = page(client, ALL)  # answered from what was read before
    assert "Newcomer" not in text and "Alpha" in text and time.monotonic() - began < 20
    let.set()
    until(lambda: "Newcomer" in page(client, ALL))


# files that cannot be read --------------------------------------------------------------------
def cut_config(small):
    file = small / "config.toml"
    good = file.read_text(encoding="utf-8")
    file.write_text(good + "\n[studio\n", encoding="utf-8")
    return lambda: file.write_text(good, encoding="utf-8")


def refused_rules(small):
    (small / "rules.toml").write_text('[[rule]]\nname = "x"\nmechanism = "nope"\n', encoding="utf-8")
    return lambda: (small / "rules.toml").write_text(AUDIT_RULES, encoding="utf-8")


def cut_routes(small):
    file = small / "routes.json"
    good = file.read_text(encoding="utf-8")
    file.write_text('{"cut": ', encoding="utf-8")
    return lambda: file.write_text(good, encoding="utf-8")


BROKEN = {  # how a file breaks, what a page says happened, and what it says is wrong
    "config": (cut_config, "OIV could not read the settings file.", ["the file is not valid TOML"]),
    "rules": (refused_rules, "OIV could not read the rules file.", ["unknown mechanism 'nope'", "/rules.toml was refused"]),
    "source": (cut_routes, "OIV could not read a file that the settings file names.", ["source 'past': the routes file", "/routes.json is unreadable"]),
}


@pytest.mark.parametrize("what", BROKEN)
def test_a_file_that_cannot_be_read_when_the_studio_starts_is_blamed_and_mending_it_is_enough(small, what):
    broken, happened, details = BROKEN[what]
    mend = broken(small)
    client = start(small)
    for path in ("/", "/sessions/any", "/mechanisms"):
        said = words(page(client, path))
        assert "The studio could not start" in said and happened in said and all(detail in said for detail in details), path
        assert not any(other in said for key, (_, other, _) in BROKEN.items() if key != what), path
    piece = client.get("/sessions/any/questions/t1-fruit")
    assert piece.status_code == 404 and "<html" not in piece.text
    mend()
    assert listed(client) == 2 and "could not" not in words(page(client, ALL))


@pytest.mark.parametrize("what", BROKEN)
def test_a_running_studio_keeps_its_last_good_read_and_says_what_could_not_be_read_again(small, what):
    broken, happened, details = BROKEN[what]
    client = start(small)
    alpha = session_id(client, "audit1", "wl_node-a_alpha")
    assert "could not read them again" not in page(client, ALL)
    mend = broken(small)
    for path in ("/", f"/sessions/{alpha}/verify", f"/sessions/{alpha}/turns/0", "/mechanisms"):
        (banner,) = re.findall(r'<p class="banner" role="status">([^<]+)</p>', page(client, path))
        before, _, after = html.unescape(banner).partition(f"{happened} ")
        assert "OIV could not read them again. This page shows what it read before." in before, path
        assert all(detail.lower() in after.lower() for detail in details), path
        assert after[0].isupper() and re.search(r"[^.][.]$", after), "whole sentences, each with a capital and one period"
    assert listed(client) == 2
    mend()
    assert listed(client) == 2 and "could not read them again" not in page(client, ALL)


def test_a_cache_in_use_by_another_copy_is_blamed_on_the_cache(small, monkeypatch):
    Store(small / "cache" / "oiv.sqlite")
    busy = sqlite3.connect(small / "cache" / "oiv.sqlite")
    busy.execute("BEGIN EXCLUSIVE")
    monkeypatch.setattr(store_module, "WAIT", 0.2)
    try:
        said = words(page(start(small), "/"))
    finally:
        busy.close()
    assert "OIV could not use its saved data." in said and "Another copy of OIV uses the cache" in said
    assert "config file" not in said and "rules file" not in said


def test_a_failure_that_names_no_file_blames_no_file(small, monkeypatch):
    def broken(*_):
        raise RuntimeError("boom")

    monkeypatch.setitem(pipeline.READERS, "probe-runs", broken)
    said = words(page(start(small), "/"))
    assert "The studio could not start" in said and "RuntimeError: boom" in said and "names no file" in said
    assert "config file" not in said and "rules file" not in said


def test_the_words_of_a_failure_wrap_and_are_never_cut_off_at_the_edge_of_their_box(small):
    """They are one long line, and the end of it says what to do."""
    cut_config(small)
    client = start(small)
    assert re.search(r'<pre class="said">[^<]*not valid TOML', page(client, ALL))
    assert re.search(r"\.said \{[^}]*white-space: pre-wrap[^}]*overflow-wrap: anywhere", client.get("/static/studio.css").text)


def test_a_long_path_in_a_reason_breaks_and_is_never_cut_off_at_the_edge_of_its_pane(studio):
    """A reason names files in full, and the end of it says what to do."""
    styles = studio.get("/static/studio.css").text + studio.get("/static/sessions.css").text
    for box in (".trouble", ".nothing p", ".finding-said"):
        assert re.search(rf"(?m)^{re.escape(box)} \{{[^}}]*overflow-wrap: anywhere", styles), box


def test_a_cache_that_fails_while_a_page_is_made_gives_a_page_that_says_so(studio, monkeypatch):
    def full(*_):
        raise CacheError("The cache /made/up/oiv.sqlite could not be used (database or disk is full).")

    paths = [f"/sessions/{session_id(studio, 'audit1', 'fp8_other2')}/verify", "/mechanisms/references/model-x.maker"]
    with monkeypatch.context() as patched:
        patched.setattr("oiv.store.Store._work", full)
        for path in paths:
            said = words(page(studio, path, 503))
            assert "OIV could not use its saved data" in said and "database or disk is full" in said and "CacheError" not in said, path
        page(studio, ALL)  # the list needs nothing from the cache
    for path in paths:
        page(studio, path)


@pytest.mark.skipif(os.name == "nt" or getattr(os, "geteuid", lambda: 1)() == 0, reason="needs a folder its owner cannot write to")
def test_a_data_folder_that_cannot_be_written_is_said_in_words_and_changes_nothing(small):
    (small / "made").mkdir()
    client = start(small)
    (small / "made").chmod(0o500)
    try:
        answer = client.post("/mechanisms/trust", data={"source": "own"}, follow_redirects=False)
    finally:
        (small / "made").chmod(0o700)
    said = words(answer.text)
    assert answer.status_code == 503 and "OIV could not save this" in said and str(small / "made") in said
    assert "make that a folder you can write to" in said and client.app.state.studio.home.settings() == {}
