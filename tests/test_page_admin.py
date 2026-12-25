"""The pages for the owner alone. The config turns them on with admin, and without it nobody finds them or a link to them."""
import re

import pytest

from conftest import build_audit_world, press
from studio_kit import page, session_id, start

OWNED = ("/mechanisms", "/attack")


def owned_routes(client) -> list[tuple[str, str]]:
    """Each address under the owner's pages and its method, with a made-up value in place of each part it takes."""
    found = []
    for route in client.app.routes:
        path = getattr(route, "path", "")
        if path.split("/")[1:2] in (["mechanisms"], ["attack"]):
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
    assert ("GET", "/mechanisms") in routes and ("POST", "/attack") in routes and ("POST", "/mechanisms/made-up/made-up") in routes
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
    return ["/", "/?from=direct", f"/sessions/{chosen}", f"/sessions/{own}", f"/sessions/{session_id(client, None, 'gamma')}",
            f"/sessions/{chosen}/questions/t1-fruit", f"/sessions/{chosen}/turns/0", "/live", "/reports", f"/reports/{report['id']}",
            "/settings", "/nowhere"]


def test_no_regular_page_links_to_the_owners_pages_without_admin(plain):
    for path in regular_pages(plain):
        text = plain.get(path).text
        links = re.findall(r'(?:href|action|formaction)="(/(?:mechanisms|attack)[^"]*)"', text)
        # the one way in that stays open builds a verification for a session that has none
        assert all(re.fullmatch(r"/mechanisms/new\?session=[0-9a-z]+", link) for link in links), (path, links)
