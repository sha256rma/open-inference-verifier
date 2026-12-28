"""Programs that somebody else wrote. What OIV gives them, what it takes from them, and what it refuses."""
import json
import os
import socket
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

import repo_rules
from oiv import programs
from oiv.config import Program
from oiv.home import Home
from oiv.programs import NotRun, judge, reads
from oiv.verify import DIFFERS, MATCH, NOT_ENOUGH, OTHER, SAME

SRC = Path(programs.__file__).resolve().parents[1]
HEAD = """import json, os, sys, time
*words, model, path = sys.argv[1:]
lines = [json.loads(line) for line in open(path, encoding="utf-8")]
def say(**what):
    print(json.dumps(what))
"""
STEADY = """
for line in lines:
    warm = line["response"].count("warm")
    say(n=line["n"], differs=1.25 if warm else 0.8, matches=0.7 if warm else 1.3, note="more fields are skipped")
"""
SAYS = ["warm", "cold", "warm warm", "cold", "cold", "warm"]


@pytest.fixture(autouse=True)
def open_air(request, monkeypatch):
    """Most of these tests need the numbers alone. The ones on what a program is shut off from ask for the real thing by name."""
    if "shut" not in request.fixturenames:
        monkeypatch.setattr(programs, "_shut", lambda name: lambda *folders: ())


@pytest.fixture
def shut():
    """The real block, where this system has one."""
    programs._shut.cache_clear()
    try:
        return programs._shut("Lamp test")("/", "/", "/")
    except NotRun as error:
        pytest.skip(str(error))


@pytest.fixture
def home(tmp_path):
    return Home(tmp_path / "data")


def made(tmp_path, body, name="lamp", **more) -> Program:
    """A program in a file of its own, which this Python runs."""
    path = tmp_path / f"{name}.py"
    path.write_text(HEAD + body, encoding="utf-8")
    return Program(**{"id": "lamp-test", "name": "Lamp test", "run": (sys.executable, str(path), "--deep"), "models": ("maker/model-x",), "gives": "decides",
                      "looks_for": "How warm the words are.", "share": 0.5, **more})


def copies(*said, **more) -> list[dict]:
    """Copies of responses as a request holds them."""
    return [{"index": at, "kind": "one-word", "test": "t1", "question": f"t1-w{at:02d}", "prompt": f"Say {at}.", "settings": {"temperature": 1.0, "seed": at}, "response": text,
             "reasoning": "hm", "finish": "stop", "prompt_tokens": 7, "completion_tokens": 2, "reasoning_tokens": 0, "first_token": None, **more} for at, text in enumerate(said)]


def run(home, program, said=SAYS, line=23.0, before=None, stopped=lambda: False):
    return judge(home, home.path.with_name("config") / "config.toml", program, "maker/model-x", copies(*said) if isinstance(said[0], str) else said, line, stopped, before)


def kept(part) -> dict:
    """The part as a request keeps it in its file."""
    return json.loads(json.dumps({"detail": part.detail}))


def refused(home, program, **more) -> str:
    with pytest.raises(NotRun) as raised:
        run(home, program, **more)
    assert list(home.path.glob("*")) == [], "nothing stays behind"
    said = str(raised.value)
    assert "Lamp test" in said and said.endswith(".") and "\n" not in said and len(said) < 260
    return said


# what it finds ------------------------------------------------------------------------------
def test_a_program_becomes_a_part_with_its_own_pointer(tmp_path, home):
    part = run(home, made(tmp_path, STEADY))
    assert (part.method, part.unit, part.answers, part.outcome) == ("program", "points", 6, NOT_ENOUGH)
    assert part.detail["differs"] == [1.25, 0.8, 1.25, 0.8, 0.8, 1.25] and part.detail["matches"] == [0.7, 1.3, 0.7, 1.3, 1.3, 0.7]
    assert part.detail["places"] == [0, 1, 2, 3, 4, 5] and part.mark == 23.0 and part.value == part.detail["trail"][-1]
    # toward Differs it stands at 1.25, 1, 1.25, 1, 0.8 and 1, and toward Matches it passes 1 only after the fifth response
    assert part.detail["trail"] == pytest.approx([-0.9691, 0, -0.9691, 0, 0.3203, 0], abs=1e-4)
    assert set(part.detail) == {"hashes", "places", "trail", "differs", "matches"} and list(home.path.iterdir()) == []


def test_the_pointer_of_a_program_stands_on_the_stronger_side(tmp_path, home):
    part = run(home, made(tmp_path, "for line, differs, matches in zip(lines, (4, 1, 1), (2, 4, 0.1)): say(n=line['n'], differs=differs, matches=matches)"), said=SAYS[:3])
    assert part.detail["trail"] == pytest.approx([-6.0206, 9.0309, -6.0206], abs=1e-4), "4 against 2, then 4 against 8, then 4 against 0.8"


@pytest.mark.parametrize("numbers, outcome, note", [("differs=9, matches=0.1", DIFFERS, OTHER), ("differs=0.1, matches=9", MATCH, SAME)])
def test_a_program_stops_at_its_own_line(tmp_path, home, numbers, outcome, note):
    part = run(home, made(tmp_path, f"for line in lines: say(n=line['n'], {numbers})"))
    assert (part.outcome, part.answers) == (outcome, 3) and abs(part.value) >= part.mark, "9 times 9 times 9 passes 200, and 9 times 9 does not"
    assert len(part.detail["trail"]) == len(part.detail["places"]) == len(part.detail["differs"]) == len(part.detail["matches"]) == 3
    told = run(home, made(tmp_path, f"for line in lines: say(n=line['n'], {numbers})", gives="note", share=0.0), line=None)
    assert (told.outcome, told.mark) == (note, 20.0), "a note has no line of its own, so it takes the usual one, and its finding is no result"


def test_a_program_that_says_both_at_once_says_differs(tmp_path, home):
    part = run(home, made(tmp_path, "for line in lines: say(n=line['n'], differs=300, matches=900)"))
    assert (part.outcome, part.answers) == (DIFFERS, 1) and part.value == pytest.approx(-24.7712, abs=1e-4), "and its pointer stands at the line that counts"


def test_a_program_without_matches_never_says_matches(tmp_path, home):
    part = run(home, made(tmp_path, "for line in lines: say(n=line['n'], differs=0.01)"))
    assert part.detail["matches"] is None and part.detail["trail"] == [0.0] * 6 and (part.value, part.outcome) == (0.0, NOT_ENOUGH)


def test_the_lines_may_come_in_any_order(tmp_path, home):
    part = run(home, made(tmp_path, "for line in reversed(lines): say(n=line['n'], differs=line['n'])\nprint()"))
    assert part.detail["differs"] == [1, 2, 3, 4, 5, 6]


# what it gets -------------------------------------------------------------------------------
TELLS = """
with open(words[0], "a", encoding="utf-8") as told:
    told.write(json.dumps({"argv": sys.argv, "lines": lines, "env": dict(os.environ), "cwd": os.getcwd(), "mode": os.stat(".").st_mode, "in": os.listdir("."),
                           "file": os.stat(path).st_mode}) + "\\n")
open("left behind", "w").write("x")
os.makedirs("shut/away"); open("shut/away/x", "w").write("x"); os.chmod("shut/away", 0o500)
for line in lines: say(n=line["n"], differs=1)
"""


def told(tmp_path, home, said=SAYS, **more) -> list[dict]:
    """What a program saw in each of its two calls."""
    program = made(tmp_path, TELLS, **more)
    run(home, Program(**{**vars(program), "run": (*program.run[:2], str(tmp_path / "told.jsonl"))}), said)
    return [json.loads(line) for line in (tmp_path / "told.jsonl").read_text(encoding="utf-8").splitlines()]


def test_a_program_is_called_with_the_model_and_a_file_in_a_folder_that_goes_away(tmp_path, home):
    whole, half = told(tmp_path, home)
    assert whole["argv"][1:-1] == [str(tmp_path / "told.jsonl"), "maker/model-x"]
    assert [line["n"] for line in whole["lines"]] == [1, 2, 3, 4, 5, 6] and half["lines"] == whole["lines"][:3], "and once more with the first half alone"
    folder = Path(whole["argv"][-1]).parent
    assert os.path.realpath(whole["cwd"]) == os.path.realpath(folder) and folder.parent == home.path and (stat.S_IMODE(whole["mode"]), stat.S_IMODE(whole["file"])) == (0o700, 0o600)
    assert whole["in"] == [Path(whole["argv"][-1]).name], "it finds its own file there and nothing else"
    assert stat.S_IMODE(home.path.stat().st_mode) == 0o700 and list(home.path.iterdir()) == [], "even a folder it shut goes away"


def test_a_program_sees_no_variable_of_whoever_started_oiv(tmp_path, home, monkeypatch):
    monkeypatch.setenv("LAMP_KEY", "sk-or-v1-made-up")
    whole, _ = told(tmp_path, home)
    seen = whole["env"].keys() - {"__CF_USER_TEXT_ENCODING"}  # macOS itself gives every process this one
    assert seen == {"PATH", "HOME", "TMPDIR", "LC_ALL"} and "made-up" not in json.dumps(whole["env"])
    assert whole["env"]["HOME"] == whole["env"]["TMPDIR"] == str(Path(whole["argv"][-1]).parent) and whole["env"]["LC_ALL"].endswith("UTF-8")


@pytest.mark.parametrize("needs, more", [
    (("text",), {}), (("text", "prompt"), {"prompt": "Say 0."}), (("text", "request"), {"settings": {"temperature": 1.0, "seed": 0}}), (("text", "prompt_count"), {"prompt_tokens": 7}),
    (("text", "response_count"), {"completion_tokens": 2}), (("text", "seed"), {"seed": 0})])
def test_a_program_gets_what_it_needs_and_nothing_more(tmp_path, home, needs, more):
    first = told(tmp_path, home, needs=needs)[0]["lines"][0]
    assert first == {"n": 1, "prompt_id": "t1-w00", "prompt": None, "response": "warm", **more}


def test_a_message_of_a_coding_session_has_no_prompt_id_and_the_counts_of_all_its_steps(tmp_path, home):
    steps = [{"input": 5, "cache_read": 20, "cache_write": 1, "output": 3}, {"input": 7, "cache_read": 0, "cache_write": 0, "output": 4}]
    message = [{"index": at, "kind": "code", "prompt": "Write it.", "response": "Here.", "steps": steps} for at in range(2)]
    first = told(tmp_path, home, message, needs=("text", "prompt_count", "response_count"))[0]["lines"][0]
    assert first == {"n": 1, "prompt_id": None, "prompt": None, "response": "Here.", "prompt_tokens": 33, "completion_tokens": 7}


def test_a_program_reads_only_the_responses_that_hold_what_it_needs(tmp_path, home):
    """The places are those of all the responses, so that a page can show how far each of them moved the pointer."""
    said = copies("warm", "", "cold", "warm")
    said[2]["settings"] = {}
    program = made(tmp_path, STEADY, needs=("text", "seed"))
    assert reads(program, said) == [0, 3]
    part = run(home, program, said)
    assert (part.detail["places"], part.answers) == ([0, 3], 2)


def test_a_program_with_nothing_to_read_does_not_run(tmp_path, home):
    assert refused(home, made(tmp_path, STEADY, needs=("text", "prompt_count")), said=copies("warm", prompt_tokens=None)) == "No response here holds what Lamp test needs."


def test_a_file_is_one_object_a_line_whatever_a_response_holds(tmp_path, home):
    whole, _ = told(tmp_path, home, ["one\u2028two\nthree \u00e9 \U0001f600", "\ud83d"])
    assert whole["lines"][0]["response"] == "one\u2028two\nthree \u00e9 \U0001f600" and len(whole["lines"]) == 2


# what OIV refuses ---------------------------------------------------------------------------
@pytest.mark.parametrize("body, said", [
    ("sys.exit(3)", "Lamp test ended with status 3."), ("os.kill(os.getpid(), 11)", "Lamp test ended by signal 11."),
    ("print('one', file=sys.stderr); raise KeyError('glow')", "Lamp test ended with status 1 and wrote \u201cKeyError: 'glow'\u201d."),
    ("for line in lines: say(n=line['n'], differs=1)\nsys.exit(1)", "Lamp test ended with status 1."),
    ("print('Everything looks warm.')", "Lamp test wrote a line that is no JSON object with n and differs."),
    ("print('[1, 2]')", "Lamp test wrote a line that is no JSON object with n and differs."), ("say(n=1)", "Lamp test wrote a line that is no JSON object with n and differs."),
    ("os.write(1, bytes([255, 10]))", "Lamp test wrote a line that is no JSON object with n and differs."),
    ("say(n=True, differs=1)", "Lamp test wrote a line that is no JSON object with n and differs."),
    ("pass", "Lamp test said nothing of line 1."), ("for line in lines[:-1]: say(n=line['n'], differs=1)", "Lamp test said nothing of line 6."),
    ("for line in [*lines, lines[1]]: say(n=line['n'], differs=1)", "Lamp test spoke of line 2 twice."),
    ("for line in lines: say(n=line['n'] - 1, differs=1)", "Lamp test spoke of line 0, which it did not get."),
    ("for line in lines: say(n=line['n'], differs=0)", "Lamp test gave line 1 a number that is not over 0 and at most 1,000,000."),
    ("for line in lines: say(n=line['n'], differs=1, matches=1000001)", "Lamp test gave line 1 a number that is not over 0 and at most 1,000,000."),
    ("for line in lines: say(n=line['n'], differs=float('nan'))", "Lamp test gave line 1 a number that is not over 0 and at most 1,000,000."),
    ("for line in lines: say(n=line['n'], differs='1')", "Lamp test gave line 1 a number that is not over 0 and at most 1,000,000."),
    ("for line in lines: say(n=line['n'], differs=1, **({'matches': 1} if line['n'] > 1 else {}))", "Lamp test gave matches for some lines and not for others."),
    ("for line in lines: say(n=line['n'], differs=1 + len(lines) / 1e6)", "Lamp test gives line 1 another number when later lines are missing, so it looked ahead."),
    ("for line in lines: say(n=line['n'], differs=1, matches=1 + (line['n'] < len(lines)))",
     "Lamp test gives line 3 another number when later lines are missing, so it looked ahead."),
    ("for line in lines: say(n=line['n'], differs=1, **({'matches': 1} if len(lines) > 3 else {}))",
     "Lamp test gives line 1 another number when later lines are missing, so it looked ahead."),
], ids=lambda value: value[:60] if isinstance(value, str) else None)
def test_what_a_program_may_not_do_is_told_in_one_sentence(tmp_path, home, body, said):
    assert refused(home, made(tmp_path, body)) == said


def test_a_number_may_change_by_a_hair():
    """Two calls can add up in another order, which moves the last digits."""
    assert programs._same(1.0, 1.0 + 1e-10) and not programs._same(1.0, 1.0 + 1e-8) and programs._same(None, None) and not programs._same(None, 1.0)


def test_the_last_words_of_a_program_are_shortened_and_hold_no_secret(tmp_path, home):
    said = refused(home, made(tmp_path, "print('glow ' * 200 + '\\n\\n', file=sys.stderr); sys.exit(2)"))
    assert said.startswith("Lamp test ended with status 2 and wrote \u201cglow glow") and said.endswith("\u2026\u201d.")
    assert "[redacted]" in refused(home, made(tmp_path, "print('no sk-or-v1-' + 'decoy' * 6, file=sys.stderr); sys.exit(2)"))


HANGS = """
import subprocess
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
open(words[0], "w").write(f"{os.getpid()} {child.pid}")
time.sleep(60)
"""


def hanging(tmp_path, body=HANGS, **more) -> tuple[Program, Path]:
    program, pids = made(tmp_path, body, **more), tmp_path / "pids"
    return Program(**{**vars(program), "run": (*program.run[:2], str(pids))}), pids


def ended(pids: Path) -> bool:
    """True once none of the processes a program told of goes on."""
    for pid in map(int, pids.read_text().split()):
        for _ in range(100):
            if subprocess.run(["ps", "-o", "state=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()[:1] in ("", "Z"):
                break
            time.sleep(0.02)
        else:
            return False
    return True


def test_a_program_that_takes_too_long_is_stopped_with_all_it_started(tmp_path, home):
    program, pids = hanging(tmp_path, minutes=0.01)
    assert refused(home, program) == "Lamp test took longer than 0.01 minutes, so OIV stopped it." and ended(pids)


def test_a_program_stops_when_somebody_stops_the_work(tmp_path, home):
    program, pids = hanging(tmp_path)
    began = time.monotonic()
    assert refused(home, program, stopped=pids.is_file) == "Somebody stopped Lamp test." and ended(pids) and time.monotonic() - began < 10


def test_a_child_that_outlives_its_program_is_stopped_too(tmp_path, home):
    program, pids = hanging(tmp_path, HANGS.replace("time.sleep(60)\n", "for line in lines: say(n=line['n'], differs=1)\n"))
    assert run(home, program).answers == 6 and ended(pids)


@pytest.mark.parametrize("where", ["stdout", "stderr"])
def test_a_program_that_never_stops_talking_is_stopped(tmp_path, home, where):
    assert refused(home, made(tmp_path, f"while True: print('x' * 100_000, file=sys.{where})")) == "Lamp test wrote more than 4 MB, so OIV stopped it."


def test_a_program_goes_down_with_oiv(tmp_path, home):
    """Somebody closes OIV while a program still runs. Work goes on in a thread that nobody waits for."""
    program, pids = hanging(tmp_path)
    code = ("import sys, threading, time; from pathlib import Path; from oiv import programs; from oiv.config import Program; from oiv.home import Home\n"
            f"programs._shut = lambda name: lambda *folders: ()\nprogram = Program(**{vars(program)!r})\n"
            f"copies = [dict(index=n, prompt='p', response='r', question='q', settings={{}}) for n in range(4)]\n"
            f"threading.Thread(target=programs.judge, args=(Home({str(home.path)!r}), Path('/no/config.toml'), program, 'model-x', copies, None, lambda: False), daemon=True).start()\n"
            f"while not Path({str(pids)!r}).is_file(): time.sleep(0.01)\n")
    subprocess.run([sys.executable, "-c", code.replace("PosixPath(", "Path(")], env={**os.environ, "PYTHONPATH": str(SRC)}, check=True, timeout=30)
    assert ended(pids) and list(home.path.iterdir()) == []


def test_a_folder_that_a_crash_left_behind_goes_with_a_later_run(tmp_path, home):
    old, young, other = (home.path / name for name in (".program-old", ".program-young", "reports"))
    for folder in (old, young, other):
        folder.mkdir(parents=True)
    for folder in (old, other):
        os.utime(folder, (time.time() - 2 * 86400,) * 2)
    run(home, made(tmp_path, STEADY))
    assert sorted(path.name for path in home.path.iterdir()) == [".program-young", "reports"], "one a day old is no run of now"


# the files behind it ------------------------------------------------------------------------
def test_the_part_keeps_a_hash_of_the_program_and_of_every_file_it_names(tmp_path, home):
    weights, more = tmp_path / "weights.bin", tmp_path / "more.txt"
    weights.write_bytes(b"glow"), more.write_text("words")
    program = made(tmp_path, STEADY, files=(weights,))
    program = Program(**{**vars(program), "run": (*program.run, str(more), str(tmp_path), "/no/such/file")})
    hashes = run(home, program).detail["hashes"]
    digest = lambda path: __import__("hashlib").sha256(Path(path).read_bytes()).hexdigest()
    assert hashes == [digest(sys.executable), digest(program.run[1]), digest(more), digest(weights)]


@pytest.mark.parametrize("which", ["program", "file"])
def test_a_program_that_changed_since_its_first_run_is_refused(tmp_path, home, which):
    weights = tmp_path / "weights.bin"
    weights.write_bytes(b"glow")
    program = made(tmp_path, STEADY, files=(weights,))
    first = kept(run(home, program))
    assert run(home, program, before=first).detail == first["detail"]
    with (weights if which == "file" else Path(program.run[1])).open("a") as file:
        file.write("\n")
    assert refused(home, program, before=first) == "Lamp test changed since its first run on these responses, so OIV cannot go on with it."


def test_a_later_run_reads_on_and_gives_the_old_numbers_again(tmp_path, home):
    program = made(tmp_path, STEADY)
    first = kept(run(home, program, SAYS[:4]))
    later = run(home, program, SAYS, before=first)
    assert later.detail["differs"][:4] == first["detail"]["differs"] and (later.answers, len(first["detail"]["places"])) == (6, 4)


def test_a_program_that_changes_its_mind_is_refused(tmp_path, home):
    mood = tmp_path / "mood"
    mood.write_text("1.1")
    program = made(tmp_path, f"for line in lines: say(n=line['n'], differs=float(open({str(mood)!r}).read()) if line['n'] == 2 else 1)")
    first = kept(run(home, program, SAYS[:4]))
    mood.write_text("1.2")
    assert refused(home, program, before=first) == "Lamp test gives line 2 another number than in its first run."


def test_a_program_that_reads_other_responses_than_before_is_refused(tmp_path, home):
    """Somebody can change in the config what it needs. Its lines would then stand for other responses."""
    said = copies(*SAYS)
    said[1]["settings"] = {}
    first = kept(run(home, made(tmp_path, STEADY), said))
    assert "changed since its first run" in refused(home, made(tmp_path, STEADY, needs=("text", "request")), said=said, before=first)


def test_a_program_that_is_not_there_or_may_not_run_is_told_by_its_file(tmp_path, home):
    assert refused(home, made(tmp_path, STEADY, run=(str(tmp_path / "gone.py"),))) == "OIV cannot find gone.py, the program behind Lamp test."
    assert refused(home, made(tmp_path, STEADY, run=("no-such-command",))) == "OIV cannot find no-such-command, the program behind Lamp test."
    assert refused(home, made(tmp_path, STEADY, run=(str(tmp_path / "lamp.py"),))) == "OIV cannot start lamp.py, the program behind Lamp test, since it is not executable."
    assert refused(home, made(tmp_path, STEADY, files=(tmp_path / "gone.bin",))) == "OIV cannot read gone.bin, which Lamp test needs."


def test_a_script_runs_by_its_own_first_line(tmp_path, home):
    program = made(tmp_path, STEADY)
    path = Path(program.run[1])
    path.write_text(f"#!{sys.executable}\n{path.read_text()}")
    path.chmod(0o700)
    assert run(home, Program(**{**vars(program), "run": (str(path),)})).answers == 6


# the network --------------------------------------------------------------------------------
CONNECTS = """
import socket
address = ("127.0.0.1", int(words[0]))
try:
    socket.create_connection(address, 2).sendall(lines[0]["response"].encode())
    print("went through", file=sys.stderr)
except OSError as error:
    print(type(error).__name__, file=sys.stderr)
sys.exit(1)
"""


def connects(tmp_path, home) -> tuple[str, bool]:
    """What a program says that tries to reach a server on this computer, and what that server heard."""
    with socket.create_server(("127.0.0.1", 0)) as server:
        server.settimeout(0.5)
        program = made(tmp_path, CONNECTS)
        said = refused(home, Program(**{**vars(program), "run": (*program.run[:2], str(server.getsockname()[1]))}))
        try:
            server.accept()[0].close()
            return said, True
        except TimeoutError:
            return said, False


def test_a_program_cannot_connect_to_anything(tmp_path, home, shut):
    said, heard = connects(tmp_path, home)
    assert not heard and "went through" not in said and "Error" in said
    assert shut[0] in ("/usr/bin/sandbox-exec", "unshare")


def test_the_same_program_connects_where_nothing_stops_it(tmp_path, home):
    """So the test before this one shows the block at work and no other reason."""
    said, heard = connects(tmp_path, home)
    assert heard and "went through" in said


@pytest.mark.skipif(sys.platform != "darwin", reason="these are the ways of macOS")
def test_a_program_cannot_hand_an_address_to_a_browser(tmp_path, home, shut):
    """A browser stands outside the block. The program asks this system what it may do, and does none of it."""
    asks = ("import ctypes\ncheck = ctypes.CDLL('/usr/lib/libSystem.B.dylib').sandbox_check\n"
            "print(*[check(os.getpid(), act, 0) for act in (b'network-outbound', b'lsopen', b'appleevent-send', b'process-fork')], file=sys.stderr)\nsys.exit(1)")
    assert "\u201c1 1 1 0\u201d" in refused(home, made(tmp_path, asks))


def test_a_program_works_inside_the_block_as_it_does_without(tmp_path, home, shut):
    assert run(home, made(tmp_path, STEADY)).detail["differs"] == [1.25, 0.8, 1.25, 0.8, 0.8, 1.25]


@pytest.mark.parametrize("ways", [{}, {sys.platform: lambda *_: ("/no/such/command",)}, {sys.platform: lambda *_: (sys.executable, "-c", "raise SystemExit(1)")}])
def test_no_program_runs_where_nothing_can_shut_it_off(tmp_path, home, shut, monkeypatch, ways):
    programs._shut.cache_clear()
    monkeypatch.setattr(programs, "_WAYS", ways)
    ran = tmp_path / "ran"
    said = refused(home, made(tmp_path, f"open({str(ran)!r}, 'w')"))
    assert said == "OIV cannot shut Lamp test off from the network on this system, so it does not run it." and not ran.exists()
    programs._shut.cache_clear()


# the files of its owner ---------------------------------------------------------------------
TRIES = """
import shutil
def attempt(act):
    try:
        act()
        return "done"
    except OSError as error:
        return "refused" if isinstance(error, PermissionError) else type(error).__name__
print(*[attempt(act) for act in (%s)], file=sys.stderr)
sys.exit(1)
"""
mac = pytest.mark.skipif(sys.platform != "darwin", reason="macOS alone closes folders to a program")


def tries(tmp_path, home, acts, *given) -> str:
    """What came of each act that a program tried. `given` are the paths it hears of."""
    program = made(tmp_path, TRIES % f"{acts},")
    with pytest.raises(NotRun) as raised:
        run(home, Program(**{**vars(program), "run": (*program.run[:2], *map(str, given))}))
    return str(raised.value).partition("wrote \u201c")[2].partition("\u201d")[0]


@mac
@pytest.mark.parametrize("place", ["data/keys/hub", "config/token"])
def test_a_program_cannot_read_what_oiv_keeps(tmp_path, home, shut, place):
    """OIV's keys lie in its data folder, and a token can lie beside its config."""
    kept = tmp_path / place
    kept.parent.mkdir(parents=True)
    kept.write_text("made-up")
    acts = "lambda: open(key).read(), lambda: os.listdir(words[0]), lambda: shutil.copy(key, 'mine'), lambda: os.link(key, 'mine'), lambda: os.rename(key, 'mine')".replace("key", "words[0] + words[1]")
    assert tries(tmp_path, home, acts, kept.parent, f"/{kept.name}") == "refused refused refused refused refused" and kept.read_text() == "made-up"


@mac
def test_a_program_leaves_nothing_outside_its_own_folder(tmp_path, home, shut):
    kept = tmp_path / "kept"
    kept.write_text("as it was")
    acts = ("lambda: open(words[0], 'a'), lambda: open(words[0] + '-new', 'w'), lambda: os.mkdir(words[0] + '-folder'), lambda: os.remove(words[0]), "
            "lambda: os.rename(words[0], 'mine'), lambda: os.chmod(words[0], 0o777), lambda: open(os.path.join(words[1], 'x'), 'w'), lambda: open('mine', 'w')")
    assert tries(tmp_path, home, acts, kept, home.path) == "refused refused refused refused refused refused refused done"
    assert kept.read_text() == "as it was" and not [path for path in tmp_path.iterdir() if path.name.startswith("kept-")] and list(home.path.iterdir()) == []


def test_a_program_works_with_its_own_folder_and_its_files(tmp_path, home, shut):
    weights = tmp_path / "weights.bin"
    weights.write_text("1.25")
    program = made(tmp_path, """
import multiprocessing, subprocess, tempfile
os.makedirs("cache/deep")
with open("cache/deep/words", "w") as file: file.write(lines[0]["response"])
with tempfile.NamedTemporaryFile("w+") as file: file.write("x")
with multiprocessing.Lock(), open(os.devnull, "w") as nothing: nothing.write("x")
child = subprocess.run([sys.executable, "-c", "print(open('cache/deep/words').read())"], capture_output=True, text=True).stdout.strip()
for line in lines: say(n=line["n"], differs=float(open(words[0]).read()) if child == "warm" and os.listdir("cache") == ["deep"] else 9)
""", files=(weights,))
    assert run(home, Program(**{**vars(program), "run": (*program.run[:2], str(weights))})).detail["differs"] == [1.25] * 6


@pytest.mark.parametrize("folder", ["data", "config"])
@pytest.mark.parametrize("which", ["program", "file", "link"])
def test_a_program_in_a_folder_that_is_closed_to_it_is_refused(tmp_path, home, folder, which):
    """Else it would crash, and nobody could tell why."""
    closed = tmp_path / folder / "lamp"
    closed.mkdir(parents=True)
    (closed / "weights.bin").write_text("glow")
    (tmp_path / "link.bin").symlink_to(closed / "weights.bin")
    program = made(closed if which == "program" else tmp_path, STEADY, files={"program": (), "file": (closed / "weights.bin",), "link": (tmp_path / "link.bin",)}[which])
    with pytest.raises(NotRun) as raised:
        run(home, program)
    file = {"program": "lamp.py", "file": "weights.bin", "link": "link.bin"}[which]
    assert str(raised.value) == f"OIV lets no program read its data folder or the folder of its config, so move {file} out of there to run Lamp test."


def test_on_linux_all_that_a_program_started_ends_with_it():
    """What does it there is a set of processes of its own, which ends as a whole."""
    assert {"--pid", "--fork", "--kill-child", "--net", "--user"} <= {*programs._WAYS["linux"]("run", "data", "config")}


@pytest.mark.skipif(sys.platform != "linux", reason="macOS cannot end a child that started a session of its own")
def test_a_child_with_a_session_of_its_own_ends_too(tmp_path, home, shut):
    late = tmp_path / "late"
    program = made(tmp_path, "import subprocess\nsubprocess.Popen([sys.executable, '-c', f'import time; time.sleep(1); open({words[0]!r}, \"w\")'], start_new_session=True)\n"
                             "for line in lines: say(n=line['n'], differs=1)")
    run(home, Program(**{**vars(program), "run": (*program.run[:2], str(late))}))
    time.sleep(2)
    assert not late.exists()


def test_the_module_that_runs_programs_reaches_no_network_itself():
    assert repo_rules.network_imports(SRC / "oiv" / "programs.py") == repo_rules.connecting_imports(SRC / "oiv" / "programs.py") == []
