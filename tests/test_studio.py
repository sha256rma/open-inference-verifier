import html
import re

import pytest
from fastapi.testclient import TestClient

from conftest import DECOY_SECRETS, PLAIN_SECRETS, build_audit_world, write_jsonl
from oiv.studio.app import create_app


@pytest.fixture(scope="module")
def studio(tmp_path_factory):
    root = build_audit_world(tmp_path_factory.mktemp("studio"))
    app = create_app(root / "config.toml", background=False, allowed_hosts=["testserver"])
    return TestClient(app), app.state.studio.workspace


def page(client, path):
    response = client.get(path)
    assert response.status_code == 200, path
    return html.unescape(response.text)


def session_id(workspace, tag, route):
    (session,) = [s for s in workspace.sessions if s.tag == tag and s.route == route]
    return session.id


def test_home_lists_every_session_with_its_result(studio):
    client, workspace = studio
    text = page(client, "/")
    assert len(re.findall(r'<a class="row"', text)) == 30
    for expected in ("Maker via Hub", "Other3 via Hub", "Maker API", "Matches Maker's service",
                     "Differs from Maker's service", "This session is the reference", "No reference loaded for this model"):
        assert expected in text, expected
    assert text.index("Gamma via Hub") < text.index("Other3 via Hub")  # newest first


def test_rows_show_a_strip_marked_where_the_slowest_rule_fired(studio):
    client, workspace = studio
    text = page(client, "/")
    row = text[text.index(f'<a class="row" href="/sessions/{session_id(workspace, "audit1", "fp8_other2")}"'):]
    row = row[:row.index("</a>")]
    assert len(re.findall(r'class="col[^"]* fired', row)) == 2 and len(re.findall(r'class="col', row)) == 48
    assert 'role="img"' in row and "A rule fired 2 times" in row and "dB" in row


def test_session_page_shows_result_readings_and_what_the_reference_cannot_say(studio):
    client, workspace = studio
    text = page(client, f"/sessions/{session_id(workspace, 'audit1', 'fp8_other2')}")
    for expected in ("Other2 via Hub", "Differs from Maker's service", "Text audit every 20 prompts",
                     "First-token probabilities every 5 prompts", "Token count on every prompt", "against a mark of",
                     "Differed at this point in 0 of 13 sessions on the reference's own service and in 12 of 12 others.",
                     "Against a 4-bit copy", "Not measured", "It cannot show which weights a host runs",
                     "200 answers", "5 honest runs"):
        assert expected in text, expected


def test_the_reference_and_unpaired_sessions_explain_themselves(studio):
    client, workspace = studio
    assert "This session is the reference" in page(client, f"/sessions/{session_id(workspace, 'ref', 'wl_node_maker')}")
    text = page(client, f"/sessions/{session_id(workspace, None, 'gamma')}")
    assert "No reference loaded for this model" in text and "model-y" in text


def test_interactions_come_fifty_to_a_page(studio):
    client, workspace = studio
    ref = session_id(workspace, "ref", "wl_node_maker")
    first = page(client, f"/sessions/{ref}")
    assert first.count('<details class="turn"') == 50 and f"/sessions/{ref}?page=4" in first
    assert page(client, f"/sessions/{ref}?page=4").count('<details class="turn"') == 50
    assert client.get(f"/sessions/{ref}?page=5").status_code == 404


def test_an_interaction_opens_to_every_saved_field_and_the_proxy_record(studio):
    client, workspace = studio
    flaky = session_id(workspace, "audit1", "wl_node_same0")
    text = page(client, f"/sessions/{flaky}/turns/0")
    for expected in ("Finish reason", "fin", "stop", "Provider reported", "hub:Maker", "Response id", "audit1-wl_node_same0-0",
                     "Token probabilities", "%", "Proxy record", "bad gateway", "attempt_failed", "retry", "40.0"):
        assert expected in text, expected
    assert "Name one" in text or "Continue this" in text or "Write a string" in text


def test_an_interaction_can_be_fetched_as_a_piece_of_a_page(studio):
    client, workspace = studio
    flaky = session_id(workspace, "audit1", "wl_node_same0")
    response = client.get(f"/sessions/{flaky}/turns/0?part=1")
    assert response.status_code == 200 and "<html" not in response.text and "<nav" not in response.text
    assert "Finish reason" in response.text and "Proxy record" in response.text


def test_pages_and_interactions_that_do_not_exist_are_404s(studio):
    client, workspace = studio
    flaky = session_id(workspace, "audit1", "wl_node_same0")
    for path in (f"/sessions/{flaky}/turns/42", f"/sessions/{flaky}/turns/-1", f"/sessions/{flaky}/turns/abc",
                 f"/sessions/{flaky}?page=0", f"/sessions/{flaky}?page=abc", "/sessions/nope/turns/0", "/nowhere"):
        response = client.get(path)
        assert response.status_code == 404 and "Sessions" in response.text, path


def test_a_failed_interaction_shows_its_error_with_secrets_masked(studio):
    client, workspace = studio
    flaky = session_id(workspace, "audit1", "wl_node_same0")
    text = page(client, f"/sessions/{flaky}/turns/40")
    assert "429" in text and "upstream said no" in text and "[redacted]" in text
    assert "Bearer abc" not in text


def test_no_page_shows_a_secret(studio):
    client, workspace = studio
    flaky = session_id(workspace, "audit1", "wl_node_same0")
    paths = ["/", "/rules"] + [f"/sessions/{s.id}" for s in workspace.sessions]
    paths += [f"/sessions/{flaky}/turns/{i}" for i in (0, 40, 41)]
    for path in paths:
        text = page(client, path)
        for secret in DECOY_SECRETS + ["cashuA", "nsec1", "sk-or-", "Bearer abc"]:
            assert secret not in text, (path, secret)
    assert "[redacted]" in page(client, f"/sessions/{flaky}/turns/41")


def test_presenting_hides_host_names_on_every_page(studio):
    client, workspace = studio
    flaky = session_id(workspace, "audit1", "wl_node_same0")
    assert client.post("/presenting", follow_redirects=False).status_code == 303
    try:
        for path in ("/", f"/sessions/{flaky}", f"/sessions/{flaky}/turns/0", "/rules"):
            text = page(client, path)
            for name in ("Maker via Hub", "Other3", "hub:Maker", "node.example", "wl_node_same0", "Maker API", "hub.example"):
                assert name not in text, (path, name)
        home = page(client, "/")
        assert "Host A" in home and "Matches Maker's service" in home
        assert "[hidden]" in page(client, f"/sessions/{flaky}/turns/0")
    finally:
        client.post("/presenting")
    assert "Maker via Hub" in page(client, "/")


def post(client, body="", **headers):
    return client.post("/presenting", content=body, follow_redirects=False,
                       headers={"content-type": "application/x-www-form-urlencoded", **headers})


def test_the_presenting_switch_refuses_other_sites(studio):
    client, _ = studio
    assert post(client, origin="http://evil.example").status_code == 403
    assert post(client, **{"sec-fetch-site": "cross-site"}).status_code == 403
    assert "Maker via Hub" in page(client, "/")


def test_the_presenting_switch_can_be_set_and_returns_to_its_page(studio):
    client, _ = studio
    try:
        answer = post(client, "next=%2Frules&to=on", origin="http://testserver")
        assert (answer.status_code, answer.headers["location"]) == (303, "/rules")
        assert post(client, "to=on").status_code == 303 and "Host A" in page(client, "/")
        assert 'aria-checked="true"' in page(client, "/rules")
    finally:
        answer = post(client, "next=%2F%2Fevil.example%2Fx&to=off")
    assert answer.headers["location"] == "/" and "Maker via Hub" in page(client, "/")


def test_rules_page_shows_the_active_rules_and_the_file(studio):
    client, workspace = studio
    text = page(client, "/rules")
    for expected in ("Text audit every 20 prompts", "every = 20", "label_at", "rules.toml", "every 20th answer", "3 dB"):
        assert expected in text, expected


def test_an_unknown_session_is_a_404_inside_the_shell(studio):
    client, _ = studio
    response = client.get("/sessions/nope")
    assert response.status_code == 404 and "No session with that address" in response.text and "Sessions" in response.text


def test_requests_addressed_to_another_host_are_refused(studio):
    client, _ = studio
    assert client.get("/", headers={"host": "evil.example"}).status_code == 400


def test_pages_load_nothing_from_other_origins(studio):
    client, workspace = studio
    for path in ("/", f"/sessions/{workspace.sessions[0].id}", "/rules"):
        response = client.get(path)
        assert "default-src 'self'" in response.headers["content-security-policy"]
        assert "unsafe" not in response.headers["content-security-policy"]
        assert response.headers["cache-control"] == "no-store" and response.headers["x-content-type-options"] == "nosniff"
        for source in re.findall(r'(?:src|href|action)="([^"]+)"', response.text):
            assert source.startswith(("/", "#", "?")), (path, source)
    assert client.get("/static/studio.css").status_code == 200 and client.get("/static/studio.js").status_code == 200
    assert client.get("/static/fonts/atkinson-hyperlegible-next-latin-400.woff2").status_code == 200


def test_health_and_progress_answer_in_json(studio):
    client, _ = studio
    assert client.get("/healthz").json() == {"ok": True}
    progress = client.get("/progress").json()
    assert progress["state"] == "ready" and progress["sessions"] == 30


def test_the_sidebar_lists_sessions_by_day_and_marks_the_current_one(studio):
    client, workspace = studio
    current = session_id(workspace, "audit2", "fp8_other5")
    text = page(client, f"/sessions/{current}")
    assert re.search(rf'href="/sessions/{current}"[^>]*aria-current="page"', text)
    assert text.count('aria-current="page"') == 1 and "Recent sessions" in text and "Local only" in text


def test_before_sessions_are_read_pages_say_so(tmp_path):
    root = build_audit_world(tmp_path / "world")
    app = create_app(root / "config.toml", background=None, allowed_hosts=["testserver"])
    client = TestClient(app)
    waiting = client.get("/")
    assert waiting.status_code == 200 and "Reading sessions" in waiting.text
    assert client.get("/progress").json()["state"] == "reading"
    app.state.studio.load(workers=0)
    assert "Maker via Hub" in html.unescape(client.get("/").text)


def test_a_config_with_no_sessions_says_what_to_do(tmp_path):
    (tmp_path / "config.toml").write_text(f'[studio]\ncache = "{tmp_path}/cache"\n')
    client = TestClient(create_app(tmp_path / "config.toml", background=False, allowed_hosts=["testserver"]))
    assert "No sessions found" in client.get("/").text


def test_while_sessions_replay_pages_say_so_and_progress_counts(tmp_path):
    root = build_audit_world(tmp_path / "world")
    app = create_app(root / "config.toml", background=None, allowed_hosts=["testserver"])
    client = TestClient(app)
    app.state.studio.open()
    text = html.unescape(client.get("/").text)
    assert "Not replayed yet" in text and "Maker via Hub" in text and "Replaying sessions" in text
    progress = client.get("/progress").json()
    assert (progress["state"], progress["done"], progress["total"]) == ("replaying", 0, 27)
    waiting = [s for s in app.state.studio.workspace.sessions if s.tag == "audit1" and s.route == "fp8_other2"][0]
    assert "waiting to be replayed" in client.get(f"/sessions/{waiting.id}").text
    app.state.studio.replay(workers=0)
    progress = client.get("/progress").json()
    assert (progress["state"], progress["done"], progress["total"]) == ("ready", 27, 27)
    text = html.unescape(client.get("/").text)
    assert "Not replayed yet" not in text and "Replaying sessions" not in text


def test_a_rules_file_that_cannot_be_read_is_explained_and_recovers_once_fixed(tmp_path):
    root = build_audit_world(tmp_path / "world")
    good = (root / "rules.toml").read_text(encoding="utf-8")
    (root / "rules.toml").write_text('[[rule]]\nname = "x"\nmechanism = "nope"\n', encoding="utf-8")
    client = TestClient(create_app(root / "config.toml", background=False, allowed_hosts=["testserver"]))
    text = html.unescape(client.get("/").text)
    assert "unknown mechanism" in text and "could not be read" in text
    assert client.get("/progress").json()["state"] == "failed"
    (root / "rules.toml").write_text(good, encoding="utf-8")
    assert "Maker via Hub" in html.unescape(client.get("/").text)


def test_a_changed_rules_file_is_picked_up_on_the_next_page(tmp_path):
    root = build_audit_world(tmp_path / "world")
    client = TestClient(create_app(root / "config.toml", background=False, allowed_hosts=["testserver"]))
    assert "every 20th answer" in client.get("/rules").text
    rules = root / "rules.toml"
    rules.write_text(rules.read_text(encoding="utf-8").replace("every = 20", "every = 10").replace("every 20 prompts", "every 10 prompts"),
                     encoding="utf-8")
    text = html.unescape(client.get("/rules").text)
    assert "every 10th answer" in text and "Text audit every 10 prompts" in text
    assert client.get("/progress").json()["state"] == "ready"


def test_values_stored_under_secret_names_are_masked_on_every_page(studio):
    client, workspace = studio
    flaky = session_id(workspace, "audit1", "wl_node_same0")
    seen = ""
    for path in ("/", f"/sessions/{flaky}", f"/sessions/{flaky}/turns/0", f"/sessions/{flaky}/turns/41"):
        text = page(client, path)
        seen += text
        for secret in PLAIN_SECRETS:
            assert secret not in text, (path, secret)
    for kept in ("attempt_failed", "httpStatus", "Api key", "x-api-key", "kept"):
        assert kept in seen, kept


def test_presenting_hides_a_host_name_inside_the_model_a_host_reported(studio):
    client, workspace = studio
    other = session_id(workspace, "audit1", "fp8_other3")
    assert "hosted/other3/model-x" in page(client, f"/sessions/{other}")
    client.post("/presenting")
    try:
        for path in ("/", f"/sessions/{other}", f"/sessions/{other}/turns/0"):
            text = page(client, path)
            assert "other3" not in text.lower(), path
        assert "hosted/[hidden]/model-x" in page(client, f"/sessions/{other}")
    finally:
        client.post("/presenting")


def test_an_answer_with_a_secret_shows_no_token_list(tmp_path):
    answer = f"Rake {DECOY_SECRETS[2]}"
    cut = [[answer[i:i + 5], -0.1, [[answer[i:i + 5], -0.1]]] for i in range(0, len(answer), 5)]
    record = {"ts": 1000.0, "t": "t1", "q": "t1-tool", "status": 200, "s": 1.0, "a": answer, "fin": "stop", "pt": 12, "ct": 9,
              "model": "vendor/model-y", "prov": "Gamma", "lp": cut}
    write_jsonl(tmp_path / "runs" / "gamma.jsonl", [record])
    (tmp_path / "config.toml").write_text(
        f'[studio]\ncache = "{tmp_path}/cache"\n\n[[source]]\nname = "direct"\nruns = "{tmp_path}/runs"\n', encoding="utf-8")
    client = TestClient(create_app(tmp_path / "config.toml", background=False, allowed_hosts=["testserver"]))
    (session,) = client.app.state.studio.workspace.sessions
    text = page(client, f"/sessions/{session.id}/turns/0")
    assert "Token probabilities" in text and "are not shown" in text and "tok-chosen" not in text
    assert "[redacted]" in text and "decoy" not in text


def test_the_stylesheet_and_the_script_are_asked_for_again_each_time_so_a_newer_copy_shows_at_once(studio):
    """Without this a browser may go on using the files of an older version for hours after an upgrade."""
    client, _ = studio
    for path in ("/static/studio.css", "/static/studio.js"):
        first = client.get(path)
        assert first.status_code == 200 and first.headers.get("cache-control") == "no-cache", path
        again = client.get(path, headers={"If-None-Match": first.headers["etag"]})
        assert again.status_code == 304 and again.headers.get("cache-control") == "no-cache", path

