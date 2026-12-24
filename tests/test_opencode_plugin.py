"""The plugin for OpenCode, run by node the way OpenCode runs it. A stand-in answers where the studio answers, with the
proof the real code gives, so the plugin and the studio are held to each other."""
import hashlib
import hmac
import json
import re
import shutil
import socket
import subprocess
import time
from pathlib import Path
from urllib.parse import parse_qs

import pytest

from made_up_host import Service
from oiv import opencode_config
from oiv.home import Home

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node is not installed, and the plugin is JavaScript")
DRIVER = Path(__file__).with_name("plugin_driver.mjs")
SHIPPED = Path(__file__).resolve().parents[1] / "integrations" / "opencode"
ONLY = {"providerID": "openrouter"}
NONE = {"state": "none", "kind": "info", "stamp": "m|t|none||", "said": "Alpha is asked before it is paid. The first call waits for the result."}
ASKED = {"state": "verifying", "kind": "info", "stamp": "m|t|verifying||", "said": "Alpha is being asked. A call that comes now waits for the result."}
PASSED = {"state": "passed", "kind": "success", "stamp": "m|t|passed|r1|1", "said": "Alpha passes. These answers look like My model X."}
HELD = {"state": "held", "kind": "error", "stamp": "m|t|held|r2|2", "said": "Alpha did not pass, so its calls are held back. Open the page to see why."}
REFUSED = ("Alpha did not pass: this call was not sent and nothing was paid for it. Open the Live calls page of Open Inference Verifier "
           "to see why, to choose another host or to let it through. Then write continue here.")
APART = ("This call cannot go through Open Inference Verifier as OpenCode is set up now, so it was not sent. "
         "Run oiv connect opencode again, or run oiv disconnect opencode to have OpenCode call OpenRouter directly again.")


def off(port: int) -> str:
    return (f"Open Inference Verifier is not running at http://127.0.0.1:{port}, so this call was not sent. "
            "Start it with oiv studio, or run oiv disconnect opencode to have OpenCode call OpenRouter directly again.")


class Studio(Service):
    """Answers where the studio answers. `proves` False leaves the proof out, and a function gives another one."""

    def __init__(self, home: Home, says=(PASSED,), proves=True, wait: float = 0.0):
        super().__init__()
        self.home, self.says, self.proves, self.wait, self.nonces = home, list(says), proves, wait, []

    def answer(self, number, asked):
        path, _, query = asked.path.partition("?")
        if path != "/live/standing":
            return 404, {}, {"error": "nothing is here"}
        nonce = parse_qs(query).get("nonce", [""])[0]
        self.nonces.append(nonce)
        time.sleep(self.wait)
        proof = self.proves(nonce) if callable(self.proves) else opencode_config.proof(self.home, nonce, self.port) if self.proves else None
        return {"oiv": 1, "page": f"http://127.0.0.1:{self.port}/live", **self.says[min(len(self.nonces), len(self.says)) - 1], **({"proof": proof} if proof else {})}


@pytest.fixture
def home(tmp_path):
    return Home(tmp_path / "data")


@pytest.fixture
def folder(tmp_path, monkeypatch):
    """Where connect puts the plugin, in a home of its own, with a stand-in for the two modules that OpenCode brings along."""
    monkeypatch.setenv("HOME", str(tmp_path / "person"))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    made = tmp_path / "person" / ".config" / "opencode"
    stub = made / "node_modules" / "@opencode" / "plugin"
    stub.mkdir(parents=True)
    (stub / "package.json").write_text(json.dumps({"name": "@opencode/plugin", "type": "module", "exports": {".": "./index.js", "./tui": "./index.js"}}))
    (stub / "index.js").write_text("export const Plugin = { define: (given) => given }\n")
    (made / "package.json").write_text(json.dumps({"type": "module"}))
    return made / "plugins" / "oiv"


def run(part: str, folder: Path, **todo) -> dict:
    done = subprocess.run([NODE, str(DRIVER), part, str(folder), json.dumps(todo)], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def free_port() -> int:
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        return free.getsockname()[1]


def secret_of(folder: Path) -> str:
    return json.loads((folder / "oiv.json").read_text())["secret"]


def proof_of(secret: str, nonce: str, port: int) -> str:
    return hmac.new(bytes.fromhex(secret), f"{nonce}:{port}".encode(), hashlib.sha256).hexdigest()


# the part in OpenCode's server ---------------------------------------------------------------
def test_a_call_goes_to_the_studio_once_the_studio_proved_itself(folder, home):
    with Studio(home) as studio:
        opencode_config.connect(studio.url, home)
        did = run("server", folder)
    assert did["id"] == "oiv" and did["only"] == {"model.request": ONLY, "http.request": ONLY, "http.response": ONLY}
    assert did["provider"] == {"settings": {"baseURL": studio.url, "timeout": 9}}, "the provider keeps what else it had"
    assert did["calls"] == [{"base": studio.url, "sent": True, "status": None, "retry": None, "said": "", "ms": did["calls"][0]["ms"]}]
    asked, = studio.requests
    assert asked.method == "GET" and re.fullmatch(r"/live/standing\?nonce=[0-9a-f]{64}", asked.path)


def test_what_is_sent_to_ask_holds_no_key_and_no_secret(folder, home):
    with Studio(home) as studio:
        opencode_config.connect(studio.url, home)
        run("server", folder, calls=2)
    sent = " ".join(f"{asked.path} {asked.headers} {asked.raw!r}" for asked in studio.requests)
    assert len(studio.requests) == 2 and "made-up-key" not in sent and secret_of(folder) not in sent and "uthorization" not in sent
    assert len(set(studio.nonces)) == 2, "each question comes with a number of its own"


def test_with_no_studio_the_call_is_not_sent_and_opencode_hears_why_at_once(folder, home):
    port = free_port()
    opencode_config.connect(f"http://127.0.0.1:{port}/v1", home)
    call, = run("server", folder)["calls"]
    assert call["sent"] is False and (call["status"], call["retry"]) == (503, "false"), "this status and this header keep OpenCode from trying again"
    assert call["said"] == off(port) and call["ms"] < 1500


@pytest.mark.parametrize("impostor", ["answers without a proof", "has another secret", "proves itself for another port", "sends letters", "sends half a proof"])
def test_another_program_on_the_studios_port_gets_no_call(folder, home, impostor):
    proofs = {"answers without a proof": False, "has another secret": lambda nonce: proof_of("ab" * 32, nonce, studio.port),
              "proves itself for another port": lambda nonce: proof_of(secret_of(folder), nonce, studio.port + 1),
              "sends letters": lambda nonce: "zz" * 32, "sends half a proof": lambda nonce: proof_of(secret_of(folder), nonce, studio.port)[:32]}
    with Studio(home, proves=proofs[impostor]) as studio:
        opencode_config.connect(studio.url, home)
        call, = run("server", folder)["calls"]
    assert call["sent"] is False and (call["status"], call["retry"], call["said"]) == (503, "false", off(studio.port))


def test_a_proof_that_was_given_before_is_worth_nothing_for_the_next_call(folder, home):
    seen = []

    def again(nonce):
        seen.append(nonce)
        return opencode_config.proof(home, seen[0], studio.port)

    with Studio(home, proves=again) as studio:
        opencode_config.connect(studio.url, home)
        first, second = run("server", folder, calls=2)["calls"]
    assert first["sent"] is True and second["sent"] is False and second["said"] == off(studio.port)


def test_a_studio_that_takes_too_long_to_answer_counts_as_off(folder, home):
    with Studio(home, wait=4.0) as studio:
        opencode_config.connect(studio.url, home)
        call, = run("server", folder)["calls"]
    assert call["sent"] is False and call["said"] == off(studio.port) and 1500 < call["ms"] < 3500, "OpenCode never hangs on a studio that does not answer"


@pytest.mark.parametrize("lost", ["the file", "the secret", "the address", "an address on another machine"])
def test_a_plugin_that_lost_its_settings_sends_nothing(folder, home, lost):
    with Studio(home) as studio:
        opencode_config.connect(studio.url, home)
        kept = json.loads((folder / "oiv.json").read_text())
        changed = {"the secret": {**kept, "secret": ""}, "the address": {"secret": kept["secret"]},
                   "an address on another machine": {**kept, "address": "http://router.example:8740/v1"}}
        (folder / "oiv.json").write_text(json.dumps(changed[lost])) if lost in changed else (folder / "oiv.json").unlink()
        did = run("server", folder)
    call, = did["calls"]
    assert call["sent"] is False and (call["status"], call["retry"], call["said"]) == (503, "false", APART)
    assert call["base"] == "https://router.example/api/v1" and did["provider"]["settings"]["baseURL"] == "https://router.example/api/v1"
    assert studio.requests == [], "it asks nobody, since it cannot tell the studio from another program"


def test_a_call_that_would_go_somewhere_else_is_not_sent(folder, home):
    with Studio(home) as studio:
        opencode_config.connect(studio.url, home)
        call, = run("server", folder, url="https://router.example/api/v1/chat/completions")["calls"]
    assert call["sent"] is False and call["said"] == APART and studio.requests == []


def test_a_call_that_is_held_back_gets_the_address_of_the_page(folder, home):
    with Studio(home) as studio:
        opencode_config.connect(studio.url, home)
        page = f"http://127.0.0.1:{studio.port}/live"
        held = lambda status, words: run("server", folder, calls=0, held={"status": status, "base": studio.url, "body": {"error": {"code": status, "message": words}}})["held"]
        told = held(422, REFUSED)
        assert told == {"status": 422, "retry": "false", "type": "application/json", "body": {"error": {"code": 422, "message": f"{REFUSED} That page is at {page}"}}}
        named = REFUSED.replace("Open Inference Verifier to", f"Open Inference Verifier at {page} to")
        assert held(422, named)["body"]["error"]["message"] == named, "a sentence that names the address already stays as it is"
        assert held(422, "The router does not know this setting.")["body"]["error"]["message"] == "The router does not know this setting."
        assert held(503, REFUSED)["body"]["error"]["message"] == REFUSED


# the part in the terminal interface ---------------------------------------------------------
def toast(said: dict, shown: int) -> dict:
    return {"title": "Open Inference Verifier", "message": said["said"], "variant": said["kind"], "duration": shown}


def test_what_is_new_about_the_host_is_shown_once_while_a_call_is_on_its_way(folder, home):
    with Studio(home, says=[NONE, ASKED, ASKED, PASSED]) as studio:
        opencode_config.connect(studio.url, home)
        did = run("tui", folder, events=["session.execution.started", "session.step.started"], toasts=2, quiet=1200)
    assert did["id"] == "oiv.tui" and did["toasts"] == [toast(ASKED, 6000), toast(PASSED, 6000)]
    assert all(re.fullmatch(r"[0-9a-f]{64}", nonce) for nonce in studio.nonces) and len(set(studio.nonces)) == len(studio.nonces) >= 4


def test_how_things_stood_before_the_window_opened_is_no_news(folder, home):
    with Studio(home, says=[HELD]) as studio:
        opencode_config.connect(studio.url, home)
        did = run("tui", folder, events=["session.step.started"], quiet=1500)
    assert did["toasts"] == [] and len(studio.requests) >= 2


def test_a_host_that_is_held_back_is_shown_for_longer(folder, home):
    with Studio(home, says=[NONE, HELD]) as studio:
        opencode_config.connect(studio.url, home)
        did = run("tui", folder, events=["session.step.started"], toasts=1)
    assert did["toasts"] == [toast(HELD, 12000)]


def test_an_answer_without_the_proof_is_shown_to_nobody(folder, home):
    with Studio(home, says=[NONE, HELD], proves=False) as studio:
        opencode_config.connect(studio.url, home)
        did = run("tui", folder, events=["session.step.started"], slash="oiv", toasts=1, quiet=1500)
    assert did["toasts"] == [{"title": "Open Inference Verifier", "variant": "warning", "duration": 9000,
                              "message": f"The studio is not running at http://127.0.0.1:{studio.port}. Start it with oiv studio."}]


def test_the_command_shows_how_the_host_stands_now_and_is_found_by_its_name(folder, home):
    with Studio(home, says=[PASSED]) as studio:
        opencode_config.connect(studio.url, home)
        did = run("tui", folder, slash="oiv", toasts=1)
    assert did["toasts"] == [toast(PASSED, 6000)], "it is shown when somebody asks, also when it is no news"
    assert did["commands"] == [{"id": "oiv.standing", "title": "How the guarded host stands", "palette": True, "slash": {"name": "oiv"}}]


def test_the_command_says_so_when_no_studio_answers(folder, home):
    port = free_port()
    opencode_config.connect(f"http://127.0.0.1:{port}/v1", home)
    did = run("tui", folder, slash="oiv", toasts=1)
    assert did["toasts"] == [{"title": "Open Inference Verifier", "variant": "warning", "duration": 9000,
                              "message": f"The studio is not running at http://127.0.0.1:{port}. Start it with oiv studio."}]


def test_the_command_says_so_when_the_plugin_lost_its_settings(folder, home):
    with Studio(home, says=[HELD]) as studio:
        opencode_config.connect(studio.url, home)
        (folder / "oiv.json").write_text(json.dumps({"address": studio.url}))
        did = run("tui", folder, events=["session.step.started"], slash="oiv", toasts=1, quiet=1200)
    assert did["toasts"] == [{"title": "Open Inference Verifier", "variant": "warning", "duration": 9000,
                              "message": "OpenCode is not connected to the studio as it is set up now. Run oiv connect opencode again."}]
    assert studio.requests == [], "without the secret it cannot tell the studio from another program, so it asks nobody"


def test_an_event_that_is_no_call_starts_no_look_and_closing_stops_the_listening(folder, home):
    with Studio(home, says=[NONE, HELD]) as studio:
        opencode_config.connect(studio.url, home)
        did = run("tui", folder, events=["session.created", "project.updated", "session.renamed"], quiet=1300)
    assert did["toasts"] == [] and len(studio.requests) == 1 and did["stopped"] == 1


# both parts ----------------------------------------------------------------------------------
def test_the_folder_that_ships_holds_the_two_parts_and_a_page_about_them():
    assert sorted(path.name for path in SHIPPED.iterdir()) == ["README.md", "server.js", "tui.js"], (
        "it is no package for a registry, since a copy from there would hold no secret and could not know the studio")
    page = " ".join((SHIPPED / "README.md").read_text(encoding="utf-8").split())
    assert "oiv connect opencode" in page and "oiv disconnect opencode" in page and "`/oiv`" in page


def shared(name: str) -> str:
    text = (SHIPPED / name).read_text(encoding="utf-8")
    return text[text.index("// The lines from here"):text.index("// The same lines end here.")]


def test_both_parts_know_the_studio_by_the_same_lines():
    assert shared("server.js") == shared("tui.js") and "timingSafeEqual" in shared("server.js") and "randomBytes(32)" in shared("server.js")


@pytest.mark.parametrize("name", ["server.js", "tui.js"])
def test_a_part_brings_nothing_along_and_names_no_address_of_its_own(name):
    text = (SHIPPED / name).read_text(encoding="utf-8")
    assert set(re.findall(r'from "([^"]+)"', text)) == {"node:crypto", "node:fs", "@opencode/plugin" if name == "server.js" else "@opencode/plugin/tui"}
    assert not re.search(r"https?://", text), "where it talks to is in the file connect writes beside it"
    assert "console." not in text and "appendFile" not in text and "writeFile" not in text, "it logs nothing and writes nothing"
