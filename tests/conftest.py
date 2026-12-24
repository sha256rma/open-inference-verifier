import json
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

DECOY_SECRETS = ["nsec1decoydecoydecoydecoydecoydecoy", "cashuAdecoytokendecoytokendecoytoken", "sk-or-v1-decoydecoydecoydecoy"]
# Values with no telling shape. Only the name they are stored under marks them as secret.
PLAIN_SECRETS = ["plain-header-value-7f3a", "plain-route-value-9c1e", "plain-field-value-2b6d"]


@pytest.fixture(scope="session", autouse=True)
def a_home_of_its_own(tmp_path_factory):
    """No test reads the config or touches the cache of the person who runs it."""
    with pytest.MonkeyPatch.context() as patched:
        patched.setenv("HOME", str(tmp_path_factory.mktemp("home")))
        patched.delenv("OIV_CONFIG", raising=False)
        yield


def line(q, answer, *, status=200, ts=1000.0, provider="hub:Alpha", pt=12, first=None, **extra):
    test = q.split("-")[0]
    if status != 200:
        return {"ts": ts, "t": test, "q": q, "status": status, "s": 0.4, "err": extra.get("err", "upstream said no")}
    record = {
        "ts": ts, "t": test, "q": q, "status": 200, "s": 1.5, "a": answer, "fin": "stop",
        "pt": pt, "ct": 3, "rt": extra.get("rt", 0), "msat": 40.0, "model": "vendor/model-x",
        "prov": provider, "fp": None, "id": extra.get("id", f"resp-{q}-{ts}"),
    }
    if first is not None:
        top = sorted(first.items(), key=lambda kv: -kv[1])
        record["lp"] = [[top[0][0], top[0][1], [[t, v] for t, v in top]], ["next", -0.2, [["next", -0.2]]]]
    if "r" in extra:
        record["r"] = extra["r"]
    return record


def press(client, session_id: str, *mechanisms: str, **headers):
    """What the button on a session's page sends. Without names it sends the usual three mechanisms."""
    chosen = list(mechanisms) or ["token-count", "first-token", "text-audit"]
    return client.post(f"/sessions/{session_id}/verify", data={"mechanism": chosen}, headers=headers, follow_redirects=False)


def write_jsonl(path: Path, records):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), encoding="utf-8")


def make_proxy_db(path: Path, response_id: str = "resp-1"):
    """A proxy daemon database with one request, and a table of decoy secrets no reader may touch."""
    db = sqlite3.connect(path)
    db.executescript("""
        CREATE TABLE requests (request_id TEXT PRIMARY KEY, method TEXT, path TEXT, requested_model_id TEXT, started_at INTEGER,
            ended_at INTEGER, duration_ms INTEGER, outcome TEXT, http_status INTEGER, final_base_url TEXT, attempt_count INTEGER,
            retry_count INTEGER, failover_count INTEGER, error_type TEXT, error_message TEXT, upstream_response_id TEXT);
        CREATE TABLE request_attempts (attempt_id TEXT PRIMARY KEY, request_id TEXT, ordinal INTEGER, kind TEXT, base_url TEXT,
            model_id TEXT, model_path TEXT, started_at INTEGER, ended_at INTEGER, http_status INTEGER, outcome TEXT,
            error_message TEXT, upstream_response_id TEXT);
        CREATE TABLE request_events (event_id TEXT PRIMARY KEY, request_id TEXT, attempt_id TEXT, sequence INTEGER,
            timestamp INTEGER, type TEXT, base_url TEXT, data TEXT);
        CREATE TABLE usage_tracking (id TEXT PRIMARY KEY, timestamp INTEGER, model_id TEXT, base_url TEXT, request_id TEXT,
            cost REAL, sats_cost REAL, prompt_tokens INTEGER, completion_tokens INTEGER, total_tokens INTEGER, provider TEXT,
            upstream_response_id TEXT, total_msats REAL, attestation TEXT);
        CREATE TABLE sdk_storage (key TEXT PRIMARY KEY, value TEXT);
    """)
    db.execute("INSERT INTO requests VALUES ('req-1','POST','/v1/chat/completions','model-x',1000,1002,1500,'succeeded',200,'https://node-a.example',2,1,0,NULL,NULL,?)", (response_id,))
    db.execute("INSERT INTO request_attempts VALUES ('att-1','req-1',1,'primary','https://node-a.example','model-x','wl:node-a:alpha',1000,1001,502,'failed','bad gateway',NULL)")
    db.execute("INSERT INTO request_attempts VALUES ('att-2','req-1',2,'retry','https://node-a.example','model-x','wl:node-a:alpha',1001,1002,200,'succeeded',NULL,?)", (response_id,))
    db.execute("INSERT INTO request_events VALUES ('ev-1','req-1','att-1',1,1000,'attempt_started','https://node-a.example','{}')")
    db.execute("INSERT INTO request_events VALUES ('ev-2','req-1','att-1',2,1001,'attempt_failed','https://node-a.example',?)",
               (json.dumps({"httpStatus": 502, "headers": {"Authorization": f"Basic {PLAIN_SECRETS[0]}"}}),))
    db.execute("INSERT INTO usage_tracking VALUES ('use-1',1002,'model-x','https://node-a.example','req-1',0.0,0.04,12,3,15,'hub:Alpha',?,40.0,NULL)", (response_id,))
    db.execute("INSERT INTO sdk_storage VALUES ('api_keys', ?)", (DECOY_SECRETS[2],))
    db.execute("INSERT INTO sdk_storage VALUES ('xcashu_tokens', ?)", (DECOY_SECRETS[1],))
    db.commit()
    db.close()


@pytest.fixture
def world(tmp_path):
    """A small made-up data folder: two runs, a question file, a routes file and a proxy database."""
    root = tmp_path / "data"
    questions = {
        "version": "test", "model": "model-x",
        "tests": {
            "t1": {"temperature": 1.0, "max_tokens": 16, "questions": [
                {"id": "t1-fruit", "text": "Name one fruit. One word."},
                {"id": "t1-tool", "text": "Name one tool. One word."}]},
            "t3": {"temperature": 1.0, "max_tokens": 20, "questions": [
                {"id": "t3-rivers", "text": "Continue this paragraph about rivers."}]},
        },
    }
    (root).mkdir()
    (root / "questions.json").write_text(json.dumps(questions), encoding="utf-8")
    routes = {
        "wl:node-a:alpha": {"group": "approved", "node": "https://node-a.example", "upstream": "https://hub.example/api/v1",
                            "endpoint": "alpha", "model_path": "wl:node-a:alpha", "whitelisted": True, "enabled": True},
        "fp8:beta/fp8": {"group": "declares fp8", "node": "https://node-a.example", "upstream": "https://hub.example/api/v1",
                         "endpoint": "beta/fp8", "model_path": "fp8:beta/fp8", "whitelisted": False, "enabled": True},
    }
    (root / "routes.json").write_text(json.dumps(routes), encoding="utf-8")
    write_jsonl(root / "runs" / "audit1" / "wl_node-a_alpha.jsonl", [
        line("t1-fruit", "Pear", ts=1000.0, first={"Pe": -0.1, "Apple": -2.5}, id="resp-1"),
        line("t1-tool", "Rake.", ts=1001.0, first={"Rake": -0.3, "Saw": -1.4}, id="resp-2"),
        line("t3-rivers", "", status=429, ts=1002.0),
        line("t3-rivers", " Rivers carry silt to the sea", ts=1003.0, id="resp-3"),
    ])
    write_jsonl(root / "runs" / "audit1" / "fp8_beta-fp8.jsonl", [
        line("t1-fruit", "Apple", ts=2000.0, provider="hub:Beta", pt=13, id="resp-4", rt=7, r="thinking about apples"),
    ])
    write_jsonl(root / "flat" / "gamma.jsonl", [
        {"ts": 3000.0, "t": "t1", "q": "t1-fruit", "status": 200, "s": 0.9, "a": "Cherry", "fin": "stop", "pt": 12,
         "ct": 2, "rt": 0, "cost": 0.00002, "model": "vendor/model-y", "prov": "Gamma", "fp": "fp_1", "lp": [["Cherry", -0.05, [["Cherry", -0.05]]]]},
    ])
    state = root / "state"
    state.mkdir()
    (state / "config.json").write_text(json.dumps({"nsec": DECOY_SECRETS[0]}), encoding="utf-8")
    make_proxy_db(state / "proxy.db")
    return root


AUDIT_RULES = """
[result]
label_at = 3.0

[[rule]]
name = "Token count on every prompt"
mechanism = "token-count"

[[rule]]
name = "First-token probabilities every 5 prompts"
mechanism = "first-token"
every = 5
[rule.when]
probabilities = true

[[rule]]
name = "Text audit every 20 prompts"
mechanism = "text-audit"
every = 20
"""


def build_audit_world(root: Path, wide: bool = False) -> Path:
    """A made-up audit: a reference, five honest runs, eight sessions on the maker's service
    reached through a router, fourteen sessions on another service, one session with
    reasoning on and one of another model. Returns the folder, which holds config.toml.

    Five questions are too few for the evidence to reach a line. A `wide` audit asks fifty more, to which
    the other service answers as another model does, so that its sessions differ and the maker's match."""
    from helpers import EVERY, QUESTIONS, WIDE, Maker

    root.mkdir(parents=True, exist_ok=True)
    question = lambda q, text: {"id": q, "text": text}
    more = [question(q, f"Name one thing from shelf {q[-2:]}. One word." if q.startswith("t1-") else f"Continue the story of house {q[-2:]}.")
            for q in (WIDE if wide else [])]
    asked = EVERY if wide else QUESTIONS
    questions = {"version": "test", "model": "model-x", "tests": {
        "t1": {"temperature": 1.0, "max_tokens": 16, "questions": [
            question("t1-fruit", "Name one fruit. One word."), question("t1-tool", "Name one tool. One word."),
            *(one for one in more if one["id"].startswith("t1-"))]},
        "t3": {"temperature": 1.0, "max_tokens": 20, "questions": [
            question("t3-rivers", "Continue this paragraph about rivers."), question("t3-winter", "Continue this paragraph about winter."),
            *(one for one in more if one["id"].startswith("t3-"))]},
        "t4": {"temperature": 1.0, "max_tokens": 88, "questions": [question("t4-digits", "Write a string of random digits.")]},
    }}
    (root / "questions.json").write_text(json.dumps(questions), encoding="utf-8")
    start = 1_800_000_000.0
    routes = {}

    def run(folder, key, maker, per_question, seed, provider, began, group="approved", **changes):
        stem = key.replace(":", "_").replace("/", "-")
        routes[key] = {"group": group, "node": "https://node.example", "upstream": "https://hub.example/api/v1",
                       "endpoint": key.split(":")[-1], "model_path": key, "whitelisted": group == "approved", "enabled": True}
        records = []
        for i, a in enumerate(maker.answers(per_question, seed=seed, questions=asked)):
            record = line(a.question, a.text, ts=began + 2.0 * i, provider=provider, pt=a.prompt_tokens,
                          first=a.first_token, id=f"{folder}-{stem}-{i}")
            record.update(changes)
            records.append(record)
        write_jsonl(root / "runs" / folder / f"{stem}.jsonl", records)
        return root / "runs" / folder / f"{stem}.jsonl"

    run("ref", "wl:node:maker", Maker(), 40, 11, "generic:api.maker.example", start)
    for i in range(5):
        run(f"self{i + 1}", "wl:node:maker", Maker(), 8, 100 + i, "generic:api.maker.example", start + 3600 * (i + 1))
    for t, tag in enumerate(("audit1", "audit2")):
        for r in range(4):
            run(tag, f"wl:node:same{r}", Maker(), 8, 200 + 10 * r + t, "hub:Maker", start + 86400 * (t + 1) + 600 * r)
        for r in range(7):
            run(tag, f"fp8:other{r}", Maker(tilt=0.3, prompt_tokens=13, taste=2), 8, 300 + 10 * r + t, f"hub:Other{r}",
                start + 86400 * (t + 1) + 6000 + 600 * r, group="declares fp8",
                **({"model": "hosted/other3/model-x"} if r == 3 else {}))
    flaky = root / "runs" / "audit1" / "wl_node_same0.jsonl"
    with flaky.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(line("t1-fruit", "", status=429, ts=start + 86400 + 90.0,
                                     err=f"upstream said no. Authorization: Bearer abc.def-123 and {DECOY_SECRETS[1]}")) + "\n")
        leaky = line("t1-tool", f"Rake {DECOY_SECRETS[2]}", ts=start + 86400 + 92.0, provider="hub:Maker", id="leaky")
        leaky["req"] = {"headers": {"x-api-key": PLAIN_SECRETS[2]}, "note": "kept"}
        handle.write(json.dumps(leaky) + "\n")
    run("audit_thinking", "wl:node:same0", Maker(), 2, 400, "hub:Maker", start + 3 * 86400, rt=9, r="thinking it over")
    write_jsonl(root / "direct" / "gamma.jsonl", [
        {"ts": start + 4 * 86400 + i, "t": "t1", "q": "t1-fruit", "status": 200, "s": 0.9, "a": "Cherry", "fin": "stop", "pt": 12,
         "ct": 2, "rt": 0, "cost": 0.00002, "model": "vendor/model-y", "prov": "Gamma", "fp": "fp_1",
         "lp": [["Cherry", -0.05, [["Cherry", -0.05]]]]} for i in range(3)])
    routes["wl:node:same0"]["api_key"] = PLAIN_SECRETS[1]
    (root / "routes.json").write_text(json.dumps(routes), encoding="utf-8")
    state = root / "state"
    state.mkdir(exist_ok=True)
    (state / "config.json").write_text(json.dumps({"nsec": DECOY_SECRETS[0]}), encoding="utf-8")
    make_proxy_db(state / "proxy.db", response_id="audit1-wl_node_same0-0")
    (root / "rules.toml").write_text(AUDIT_RULES, encoding="utf-8")
    honest = ", ".join(f'"{root}/runs/self{i + 1}/wl_node_maker.jsonl"' for i in range(5))
    (root / "config.toml").write_text(f"""
[studio]
port = 8741
rules = "{root}/rules.toml"
cache = "{root}/cache"
data = "{root}/data"

[service]
name = "Example Lab"

[display.routers]
hub = "Hub"

[display.hosts]
"api.maker.example" = "Maker API"

[[source]]
name = "past"
runs = "{root}/runs"
questions = "{root}/questions.json"
routes = "{root}/routes.json"
proxy_db = "{root}/state/proxy.db"
model = "model-x"

[[source]]
name = "direct"
runs = "{root}/direct"
via = "hub"

[[reference]]
id = "model-x.maker"
label = "Maker's service"
kind = "maker-api"
model = "model-x"
adapter = "probe-runs"
reference_run = "{root}/runs/ref/wl_node_maker.jsonl"
honest_runs = [{honest}]
questions = "{root}/questions.json"
same_service = ["generic:api.maker.example", "hub:Maker"]
seed = 11
""", encoding="utf-8")
    return root


@pytest.fixture(scope="session")
def audit_world(tmp_path_factory):
    """The made-up audit, built once. Tests must not change its files."""
    return build_audit_world(tmp_path_factory.mktemp("audit"))
