"""The pages for the owner alone. The config turns them on with admin, and without it nobody finds them or a link to them."""
import re

import pytest

from conftest import build_audit_world, press
from studio_kit import page, part, session_id, start, words

OWNED = ("/requests", "/models", "/mechanisms", "/attack")


def owned_routes(client) -> list[tuple[str, str]]:
    """Each address under the owner's pages and its method, with a made-up value in place of each part it takes."""
    found = []
    for route in client.app.routes:
        path = getattr(route, "path", "")
        if f"/{path.split('/')[1]}" in OWNED:
            for method in sorted(route.methods - {"HEAD"}):
                found.append((method, re.sub(r"\{[^}]+\}", "made-up", path)))
    return found


@pytest.fixture(scope="module")
def plain(tmp_path_factory):
    """A studio of somebody who is no admin, with one report. No test may change it further."""
    client = start(build_audit_world(tmp_path_factory.mktemp("plain")))
    assert press(client, session_id(client, "audit1", "fp8_other2")).status_code == 303
    return client


@pytest.fixture(scope="module")
def owner(tmp_path_factory):
    return start(build_audit_world(tmp_path_factory.mktemp("owner")), admin=True)


def test_every_address_of_the_owners_pages_is_not_found_without_admin(plain):
    routes = owned_routes(plain)
    assert {("GET", "/mechanisms"), ("POST", "/attack"), ("POST", "/mechanisms/made-up/made-up"), ("POST", "/requests/made-up/run"), ("GET", "/models")} <= set(routes)
    asked = routes + [("GET", "/mechanisms/new"), ("GET", "/mechanisms/references/model-x.maker"), ("GET", "/attack?report=x"),
                      ("GET", "/mechanisms?tab=references"), ("POST", "/mechanisms/trust"), ("GET", "/mechanisms/made-up/more/parts")]
    for method, path in asked:
        if path.startswith("/mechanisms/new") and not (method == "GET" and path == "/mechanisms/new"):
            continue  # the simple way to build a verification stays open, and its own tests hold it
        answer = plain.request(method, path, follow_redirects=False)
        assert answer.status_code == 404 and "No page with that address" in answer.text and '<nav class="side"' in answer.text, (method, path)
    held = plain.app.state.studio
    assert held.jobs.busy() == [] and "trusted" not in held.home.settings()


def test_a_host_header_that_bends_the_address_opens_no_owners_page(plain):
    for host in ("testserver:80/x", "testserver/x", "127.0.0.1:80/a/b"):
        answer = plain.get("/mechanisms", headers={"host": host})
        assert answer.status_code in (400, 404) and "Verification mechanisms</h1>" not in answer.text, host


def test_the_owner_opens_every_page_as_before(owner):
    for path in ("/mechanisms", "/mechanisms?tab=references", "/mechanisms/references/model-x.maker", "/attack", "/mechanisms/new"):
        page(owner, path)
    for method, path in owned_routes(owner):
        if method == "POST" and "made-up" not in path and not path.startswith("/mechanisms/new"):
            assert "No page with that address" not in owner.post(path, follow_redirects=False).text, path


def regular_pages(client) -> list[str]:
    chosen, own = session_id(client, "audit1", "fp8_other2"), session_id(client, "ref", "wl_node_maker")
    (report,) = client.app.state.studio.reports.all()
    return ["/", "/?from=direct", f"/sessions/{chosen}/verify", f"/sessions/{own}/verify", f"/sessions/{session_id(client, None, 'gamma')}/verify",
            f"/sessions/{chosen}/questions/t1-fruit", f"/sessions/{chosen}/turns/0", "/live", "/reports", f"/reports/{report['id']}",
            "/settings", "/nowhere"]


def test_no_regular_page_links_to_the_owners_pages_without_admin(plain):
    for path in regular_pages(plain):
        text = plain.get(path).text
        links = re.findall(r'(?:href|action|formaction)="(/(?:requests|models|mechanisms|attack)[^"]*)"', text)
        # the one way in that stays open builds a verification for a session that has none
        assert all(re.fullmatch(r"/mechanisms/new\?session=[0-9a-z]+", link) for link in links), (path, links)


# the Verification pane -------------------------------------------------------------------------
NAMES = ("Text audit", "Token count", "First-token", "first-token", "token count", "mechanism")


@pytest.fixture
def fresh(tmp_path):
    return start(build_audit_world(tmp_path / "world"))


def test_somebody_who_is_no_admin_sees_one_button_and_what_the_answers_get_compared_with(plain):
    pane = part(page(plain, f"/sessions/{session_id(plain, 'audit1', 'wl_node_same1')}/verify"), "Verification")
    said = words(pane)
    assert "Verify inference" in said and "Compared with Maker's service" in said
    assert 'name="mechanism"' not in pane and 'role="switch"' not in pane and not any(name in said for name in NAMES), said
    assert "Trusted source" not in said and "Example Lab" not in said and "Change" not in said


def test_the_admin_keeps_the_mechanisms_and_their_switches(owner):
    pane = part(page(owner, f"/sessions/{session_id(owner, 'audit1', 'wl_node_same1')}/verify"), "Verification")
    said = words(pane)
    assert 'role="switch" name="mechanism" value="text-audit"' in pane and "Text audit" in said and "Compared with Maker's service" in said
    assert "Trusted source" not in said and "Example Lab" not in said


def test_a_press_by_somebody_who_is_no_admin_uses_every_mechanism_that_is_on_whatever_the_form_says(fresh):
    chosen = session_id(fresh, "audit1", "fp8_other2")
    where = press(fresh, chosen, "token-count").headers["location"]
    job = fresh.app.state.studio.jobs.latest("verify", chosen)
    assert job.view["chosen"] == {"token-count", "first-token", "text-audit"}
    pane = part(page(fresh, where), "Verification")
    said = words(pane)
    assert "Differs" in said and "Open the report" in said and pane.count('<svg class="scale"') == 1
    assert "Attack this result" not in said and not any(name in said for name in NAMES), said
    assert "Verify again" in said


def test_a_press_by_the_admin_uses_the_mechanisms_the_form_names(tmp_path):
    client = start(build_audit_world(tmp_path / "world"), admin=True)
    chosen = session_id(client, "audit1", "fp8_other2")
    press(client, chosen, "token-count")
    assert client.app.state.studio.jobs.latest("verify", chosen).view["chosen"] == {"token-count"}


def test_a_model_without_a_verification_offers_to_build_one(plain, owner):
    for client in (plain, owner):
        gamma = session_id(client, None, "gamma")
        pane = part(page(client, f"/sessions/{gamma}/verify"), "Verification")
        said = words(pane)
        assert f'href="/mechanisms/new?session={gamma}">' in pane and "Build a verification" in said and "Verify inference" not in said
    assert not any(name in words(part(page(plain, f"/sessions/{session_id(plain, None, 'gamma')}/verify"), "Verification")) for name in NAMES)


# reports ------------------------------------------------------------------------------------
def test_a_report_keeps_its_result_for_somebody_who_is_no_admin_and_leads_to_no_admin_page(plain, monkeypatch):
    (report,) = plain.app.state.studio.reports.all()
    text = page(plain, f"/reports/{report['id']}")
    said = words(text)
    assert '<section class="verdict" data-outcome="unclear"' in text and "Can’t tell The responses ran out" in said
    assert "/attack" not in text and "/mechanisms" not in text and "Attack this result" not in said
    assert "Trusted source" not in said and "Example Lab" not in words(part(text, "What OIV compared with"))
    monkeypatch.setattr(plain.app.state.studio, "owner", True)
    theirs = page(plain, f"/reports/{report['id']}")
    assert theirs.count("<section") == text.count("<section") and theirs.count('<svg class="scale"') == text.count('<svg class="scale"')
    assert "Attack this result" in words(theirs) and "Reference source Example Lab" in words(theirs)
