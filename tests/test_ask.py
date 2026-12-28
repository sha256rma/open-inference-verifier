"""Asking a host a list of questions. The hosts in these tests are made up and run on this machine, on ports the system picks."""
import _thread
import errno
import json
import math
import os
import stat
import threading
import time
from collections import Counter

import pytest

from made_up_host import KEY, Host, Raw, Service, refusal, shown_of, token
from oiv import ask, wire
from oiv.sessions.probe_runs import each_line

TESTS = {
    "w": {"temperature": 1.0, "max_tokens": 8, "statistics": ["one-word"], "questions": [
        {"id": "w-fruit", "text": "Name a fruit. Answer with one word."}, {"id": "w-tool", "text": "Name a kitchen tool. Answer with one word."}]},
    "c": {"temperature": 0.7, "max_tokens": 20, "statistics": ["hamming-50", "first-word"], "questions": [
        {"id": "c-river", "text": "Go on with this text. The river bends east past the mill and"}]},
}


class Questions:
    """Stands in for a question set, with the one method ask.py calls on it."""

    def __init__(self, tests: dict = TESTS):
        self.name, self.tests = "made up", tests

    def questions(self) -> list[tuple[str, str, str, dict]]:
        return [(test, question["id"], question["text"], {name: value for name, value in spec.items() if name != "questions"})
                for test, spec in self.tests.items() for question in spec["questions"]]


ONE = [ask.Job("w", "w-fruit", "Name a fruit. Answer with one word.", 1.0, 8)]


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    """The waits between two tries, short enough for a test."""
    monkeypatch.setattr(ask, "WAITS", (0.01, 0.02, 0.03, 0.04))


@pytest.fixture(autouse=True)
def nothing_is_left(tmp_path):
    """After every test, no file holds the key, every line of a run file reads as the format says, and no thread is left."""
    yield
    for path in tmp_path.rglob("*.jsonl"):
        assert not shown_of(KEY, path.read_text(encoding="utf-8"))
        assert [problem for _, _, _, problem in each_line(path) if problem] == []
    assert [thread.name for thread in threading.enumerate() if thread.name.startswith("oiv")] == []


def ask_all(service, jobs, path, tag="alpha", reasoning=False, **more) -> ask.Summary:
    return ask.run(ask.Host(service.url, "vendor/model-x", tag, KEY, reasoning), jobs, path, **more)


def lines(path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").split("\n") if line]


def one_answer(answer, tmp_path, **more) -> dict:
    """The line that is written for one answer of a host. `answer` is made from the good one."""
    with Host() as host:
        host.bend = lambda number, asked: answer(host.good(number, asked)) if callable(answer) else answer
        ask_all(host, ONE, tmp_path / "answers.jsonl", **more)
    line, = lines(tmp_path / "answers.jsonl")
    return line


# which questions --------------------------------------------------------------------------
def test_every_question_is_asked_as_often_as_wanted():
    jobs = ask.jobs(Questions(), 5)
    assert Counter(job.question for job in jobs) == {"w-fruit": 5, "w-tool": 5, "c-river": 5}
    assert {job for job in jobs if job.test == "c"} == {
        ask.Job("c", "c-river", "Go on with this text. The river bends east past the mill and", 0.7, 20)}


def test_a_number_can_be_given_by_test_or_by_question():
    count = lambda per_question: Counter(job.question for job in ask.jobs(Questions(), per_question))
    assert count({"w": 3, "c": 2}) == {"w-fruit": 3, "w-tool": 3, "c-river": 2}
    assert count({"w": 3, "w-tool": 1}) == {"w-fruit": 3, "w-tool": 1}      # what is not named is not asked


def test_only_the_named_tests_or_questions_are_asked():
    names = lambda only: {job.question for job in ask.jobs(Questions(), 2, only=only)}
    assert names(None) == {"w-fruit", "w-tool", "c-river"} and names(["w"]) == {"w-fruit", "w-tool"}
    assert names(["c", "w-tool"]) == {"c-river", "w-tool"} and names([]) == set()


def test_the_order_follows_from_the_seed_alone():
    assert ask.jobs(Questions(), 20) == ask.jobs(Questions(), 20, seed=0) != ask.jobs(Questions(), 20, seed=1)


def test_a_run_that_stops_early_holds_as_many_answers_for_one_question_as_for_another():
    jobs = ask.jobs(Questions(), 30, seed=4)
    for end in range(1, len(jobs) + 1):
        counts = Counter(job.question for job in jobs[:end])
        assert max(counts.values()) - min(counts[name] for name in ("w-fruit", "w-tool", "c-river")) <= 1
    assert [job.question for job in jobs[:3]] != [job.question for job in jobs[3:6]] or [
        job.question for job in jobs[3:6]] != [job.question for job in jobs[6:9]]


@pytest.mark.parametrize("missing", ["temperature", "max_tokens"])
def test_a_question_without_its_settings_is_refused_by_name(missing):
    tests = {"w": {name: value for name, value in TESTS["w"].items() if name != missing}}
    with pytest.raises(ValueError, match=f"w-fruit has no {missing}"):
        ask.jobs(Questions(tests), 1)


# what it will cost ------------------------------------------------------------------------
def test_an_estimate_counts_every_request_and_the_longest_answers():
    jobs = ask.jobs(Questions(), {"w": 10, "c": 5})
    found = ask.estimate(jobs, ask.Price(1e-6, 4e-6))
    assert (found.requests, found.tokens_out) == (25, 20 * 8 + 5 * 20)
    assert found.dollars == pytest.approx(found.tokens_in * 1e-6 + found.tokens_out * 4e-6)
    assert ask.estimate(jobs, None) == ask.Estimate(25, found.tokens_in, found.tokens_out, None)
    assert ask.estimate([], ask.Price(1, 1)) == ask.Estimate(0, 0, 0, 0)


def test_an_estimate_is_no_lower_than_the_bill_of_a_host_that_answers_at_full_length(tmp_path):
    jobs = ask.jobs(Questions(), 12)
    with Host(price=(2e-6, 6e-6), template=68, long=True) as host:
        summary = ask_all(host, jobs, tmp_path / "answers.jsonl")
    found, answers = ask.estimate(jobs, ask.Price(2e-6, 6e-6)), lines(tmp_path / "answers.jsonl")
    assert summary.done == found.requests == 36 and summary.dollars == pytest.approx(host.billed)
    assert sum(line["pt"] for line in answers) <= found.tokens_in and sum(line["ct"] for line in answers) == found.tokens_out
    assert 0.5 * found.dollars < host.billed <= found.dollars


HARD = {"plain words": "Name a kitchen tool. Answer with one word. " * 4, "digits": "31415926535897932384626433832795028841971693993751",
        "marks": "if (a[i] != b[j]) { x += (y * z) / 2; } // " * 3, "another script": "\u8bf7\u8bf4\u51fa\u4e00\u79cd\u6c34\u679c" * 4,
        "a rare script": "\u1200\u1208\u1210\u1218\u1220" * 6, "pictures": "\U0001f34e\U0001f680\u2764\ufe0f" * 6, "half a character": "a\ud83cb", "nothing": ""}


@pytest.mark.parametrize("what", HARD)
def test_an_estimate_holds_for_text_a_model_cuts_into_small_tokens(what):
    """At worst a model spends a token on each byte of a digit, a mark or a letter it rarely sees, and one on about four plain letters."""
    text = HARD[what]
    rare = [c for c in text if not (c.isascii() and (c.isalpha() or c == " "))]
    worst = 68 + math.ceil((len(text) - len(rare)) / 4) + len("".join(rare).encode("utf-8", "surrogatepass"))
    assert ask.estimate([ask.Job("w", "w-x", text, 1.0, 8)], None).tokens_in >= worst


# what is sent -----------------------------------------------------------------------------
def body_of(tmp_path, tag="alpha", reasoning=False) -> tuple[str, dict]:
    with Host() as host:
        ask_all(host, ONE, tmp_path / "answers.jsonl", tag, reasoning)
    asked, = host.requests
    assert asked.header("Authorization") == f"Bearer {KEY}" and asked.method == "POST"
    return asked.path, asked.body


def test_a_host_behind_the_router_gets_the_request_all_audits_send(tmp_path):
    path, body = body_of(tmp_path)
    assert path == "/v1/chat/completions" and body == {
        "model": "vendor/model-x", "messages": [{"role": "user", "content": "Name a fruit. Answer with one word."}], "temperature": 1.0,
        "max_tokens": 8, "reasoning": {"enabled": False}, "logprobs": True, "top_logprobs": 5,
        "provider": {"only": ["alpha"], "allow_fallbacks": False}, "usage": {"include": True}}


def test_reasoning_is_left_on_where_that_is_what_is_audited(tmp_path):
    assert body_of(tmp_path, reasoning=True)[1]["reasoning"] == {"enabled": True}


def test_a_direct_address_gets_no_field_that_only_the_router_knows(tmp_path):
    assert set(body_of(tmp_path, tag=None, reasoning=True)[1]) == {"model", "messages", "temperature", "max_tokens", "logprobs", "top_logprobs"}


def test_the_router_itself_gets_its_fields_and_picks_the_host_where_none_is_named(tmp_path, monkeypatch):
    with Host() as host:
        monkeypatch.setattr(wire, "ROUTER", host.url)
        ask_all(host, ONE, tmp_path / "answers.jsonl", tag=None)
    body = host.requests[0].body
    assert body["usage"] == {"include": True} and body["reasoning"] == {"enabled": False} and "provider" not in body


def test_an_address_may_end_in_a_slash(tmp_path):
    with Host() as host:
        ask.run(ask.Host(host.url + "/", "vendor/model-x"), ONE, tmp_path / "answers.jsonl")
    assert host.requests[0].path == "/v1/chat/completions" and host.requests[0].header("Authorization") is None


# what is written --------------------------------------------------------------------------
def test_an_answer_is_written_in_the_form_of_a_probe_run(tmp_path):
    before = time.time()
    line = one_answer(lambda answer: answer, tmp_path)
    assert before - 0.001 <= line.pop("ts") <= time.time() and 0 < line.pop("s") < 5
    assert line.pop("cost") == pytest.approx(18 * 2e-6 + 2 * 6e-6)
    assert line == {
        "t": "w", "q": "w-fruit", "status": 200, "a": "Rake", "fin": "stop", "pt": 18, "ct": 2, "rt": 0, "model": "vendor/model-x-1017",
        "prov": "Alpha", "fp": "fp-1", "id": "gen-0",
        "lp": [["R", -0.1, [["R", -0.1], ["S", -2.5]]], ["ake", -0.01, [["ake", -0.01]]], ["", -0.2, [["", -0.2]]]]}
    (_, _, turn, problem), = each_line(tmp_path / "answers.jsonl")
    assert problem is None and turn.ok and (turn.answer, turn.prompt_tokens, turn.provider) == ("Rake", 18, "Alpha")
    assert turn.first_token == {"R": -0.1, "S": -2.5} and turn.logprob_tokens == 3


CONTENT = {
    "text": ("Pear", "Pear", None), "nothing": (None, "", None), "an empty text": ("", "", None), "parts": (
        [{"type": "text", "text": "Pe"}, {"type": "output_text", "text": "ar"}], "Pear", None), "words in a list": (["Pe", "ar"], "Pear", None),
    "a part that thinks": ([{"type": "thinking", "thinking": [{"type": "text", "text": "A fruit."}]}, {"type": "text", "text": "Pear"}], "Pear", "A fruit."),
    "a part that thinks in one text": ([{"type": "thinking", "thinking": "A fruit."}, {"type": "text", "text": "Pear"}], "Pear", "A fruit."),
    "parts of other kinds": ([{"type": "image"}, 7, None, {"type": "text", "text": None}, {"text": "Pear"}], "Pear", None), "an empty list": ([], "", None),
    "one part alone": ({"type": "text", "text": "Pear"}, "Pear", None), "a number": (7, "", None),
}


@pytest.mark.parametrize("how", CONTENT)
def test_the_text_of_an_answer_is_found_in_each_form_hosts_send(how, tmp_path):
    content, text, thought = CONTENT[how]
    line = one_answer(lambda answer: answer["choices"][0]["message"].update(content=content) or answer, tmp_path)
    assert line["status"] == 200 and line["a"] == text and line.get("r") == thought


REASONING = {
    "as the router sends it": ({"reasoning": "A fruit."}, "A fruit."), "as many hosts send it": ({"reasoning_content": "A fruit."}, "A fruit."),
    "as a local server sends it": ({"thinking": "A fruit."}, "A fruit."), "twice": ({"reasoning": "A fruit.", "reasoning_content": "A fruit."}, "A fruit."),
    "in details": ({"reasoning": None, "reasoning_details": [{"type": "reasoning.text", "text": "A fr"}, {"type": "reasoning.summary", "summary": "uit."},
                                                             {"type": "reasoning.encrypted", "data": "x"}, 7]}, "A fruit."),
    "empty": ({"reasoning": "", "reasoning_details": []}, None), "null": ({"reasoning": None}, None), "of another kind": ({"reasoning": {"a": 1}}, None),
}


@pytest.mark.parametrize("how", REASONING)
def test_the_reasoning_a_host_sends_is_kept_beside_the_answer(how, tmp_path):
    fields, thought = REASONING[how]
    line = one_answer(lambda answer: answer["choices"][0]["message"].update(fields) or answer, tmp_path, reasoning=True)
    assert line["a"] == "Rake" and line.get("r") == thought and ("r" in line) is (thought is not None)


P = token("Pe", -0.1, ("Pe", -0.1), ("App", -2.5))
FIRST = ["Pe", -0.1, [["Pe", -0.1], ["App", -2.5]]]
PROBABILITIES = {
    "as asked for": ({"content": [P, token("ar", -0.2, ("ar", -0.2))]}, [FIRST, ["ar", -0.2, [["ar", -0.2]]]]),
    "more places than are kept": ({"content": [P] * 9}, [FIRST] * 3),
    "null": (None, None), "an empty object": ({}, None), "null inside": ({"content": None}, None), "an empty list": ({"content": []}, None),
    "a list alone": ([P], [FIRST]), "no other tokens listed": ({"content": [{"token": "Pe", "logprob": -0.1}]}, [["Pe", -0.1, []]]),
    "an empty list of others": ({"content": [token("Pe", -0.1)]}, [["Pe", -0.1, []]]),
    "null in place of the others": ({"content": [{"token": "Pe", "logprob": -0.1, "top_logprobs": None}]}, [["Pe", -0.1, []]]),
    "null for the token itself": ({"content": [token("Pe", None, ("Pe", -0.1))]}, [["Pe", None, [["Pe", -0.1]]]]),
    "null among the others": ({"content": [token("Pe", -0.1, ("Pe", -0.1), ("App", None))]}, [["Pe", -0.1, [["Pe", -0.1]]]]),
    "a whole number": ({"content": [token("Pe", 0, ("Pe", 0), ("App", -9999))]}, [["Pe", 0, [["Pe", 0], ["App", -9999]]]]),
    "a first place that cannot be read": ({"content": [{"logprob": -0.1}, P]}, None),
    "a second place that cannot be read": ({"content": [P, "ar", P]}, [FIRST]),
    "others of another kind": ({"content": [{"token": "Pe", "logprob": -0.1, "top_logprobs": [7, {"token": 7, "logprob": 1}, {"token": "App", "logprob": -2.5}]}]},
                               [["Pe", -0.1, [["App", -2.5]]]]),
    "the older form": ({"tokens": ["Pe", "ar"], "token_logprobs": [-0.1, None], "top_logprobs": [{"Pe": -0.1, "App": -2.5}, None]},
                       [FIRST, ["ar", None, []]]),
    "the older form with no others": ({"tokens": ["Pe"], "token_logprobs": [-0.1]}, [["Pe", -0.1, []]]),
    "a text": ("none", None),
}


@pytest.mark.parametrize("how", PROBABILITIES)
def test_token_probabilities_are_kept_for_the_first_places_in_each_form_hosts_send(how, tmp_path):
    sent, kept = PROBABILITIES[how]
    line = one_answer(lambda answer: answer["choices"][0].update(logprobs=sent) or answer, tmp_path)
    assert line.get("lp") == kept and ("lp" in line) is (kept is not None)


def test_a_probability_of_zero_that_is_no_number_counts_as_a_token_not_listed(tmp_path):
    answer = {"choices": [{"message": {"content": "Pear"}, "logprobs": {"content": [token("Pe", -0.1, ("Pe", -0.1), ("App", -math.inf))]}}]}
    assert one_answer((200, {}, json.dumps(answer).encode()), tmp_path)["lp"] == [["Pe", -0.1, [["Pe", -0.1]]]]


def test_what_a_host_leaves_out_is_null_and_never_made_up(tmp_path):
    line = one_answer({"choices": [{"message": {"content": "Pear"}}]}, tmp_path)
    assert {name: value for name, value in line.items() if name not in ("ts", "s")} == {
        "t": "w", "q": "w-fruit", "status": 200, "a": "Pear", "fin": None, "pt": None, "ct": None, "rt": None, "model": None, "prov": None, "fp": None,
        "id": None}


@pytest.mark.parametrize("odd", ["12", True, -1, float("nan"), float("inf"), [], {}, None])
def test_a_count_or_a_name_of_the_wrong_kind_is_null(odd, tmp_path):
    answer = {"id": 7, "model": ["x"], "provider": {"name": "Alpha"}, "system_fingerprint": 1, "choices": [{"finish_reason": 3, "message": {"content": "Pear"}}],
              "usage": {"prompt_tokens": odd, "completion_tokens": odd, "cost": odd, "completion_tokens_details": {"reasoning_tokens": odd}}}
    line = one_answer((200, {}, json.dumps(answer).encode()), tmp_path)
    assert line["a"] == "Pear" and {name for name, value in line.items() if value is None} == {"fin", "pt", "ct", "rt", "model", "prov", "fp", "id"}
    assert "cost" not in line


def test_the_cost_is_what_the_host_states_or_else_worked_out_from_the_price(tmp_path):
    price = ask.Price(1e-6, 3e-6)
    line = one_answer(lambda answer: answer, tmp_path, price=price)
    assert line["cost"] == pytest.approx(18 * 2e-6 + 2 * 6e-6)
    (tmp_path / "answers.jsonl").unlink()
    line = one_answer(lambda answer: answer["usage"].pop("cost") and answer, tmp_path, price=price)
    assert line["cost"] == pytest.approx(18 * 1e-6 + 2 * 3e-6)
    (tmp_path / "answers.jsonl").unlink()
    assert "cost" not in one_answer(lambda answer: answer["usage"].pop("cost") and answer, tmp_path)
    (tmp_path / "answers.jsonl").unlink()
    assert one_answer(lambda answer: answer["usage"].update(cost=0) or answer, tmp_path, price=price)["cost"] == 0      # a free answer is free


@pytest.mark.parametrize("text", ["two\nlines\r\n", "one\u2028two\u2029three\x85four", "\u68a8 \U0001f350", "half \ud83c of one", '"quoted" \\ back', "\x00"])
def test_every_answer_takes_one_line_whatever_is_in_it(text, tmp_path):
    line = one_answer(lambda answer: answer["choices"][0]["message"].update(content=text) or answer, tmp_path)
    assert line["a"] == text and (tmp_path / "answers.jsonl").read_bytes().count(b"\n") == 1


# questions that get no answer -------------------------------------------------------------
@pytest.mark.parametrize("status", [429, 500, 502, 503, 529])
def test_a_busy_or_failing_host_is_asked_up_to_five_times_and_then_the_question_counts_as_failed(status, tmp_path):
    with Host() as host:
        host.bend = lambda number, asked: refusal(status, "The upstream is full") if number else None
        summary = ask_all(host, ONE * 2, tmp_path / "answers.jsonl")
    good, bad = lines(tmp_path / "answers.jsonl")
    assert len(host.requests) == 1 + 5 and good["status"] == 200
    assert bad.pop("ts") > good["ts"] and 0 <= bad.pop("s") < 5
    assert bad == {"t": "w", "q": "w-fruit", "status": status, "err": "The upstream is full"}
    assert (summary.done, summary.failed, summary.stopped) == (1, 1, "") and "1 prompt got no response" in summary.trouble


def test_a_question_that_gets_its_answer_at_a_later_try_leaves_one_line(tmp_path):
    with Host() as host:
        host.bend = lambda number, asked: refusal(503, "Waking up") if number < 3 else None
        summary = ask_all(host, ONE, tmp_path / "answers.jsonl")
    line, = lines(tmp_path / "answers.jsonl")
    assert line["status"] == 200 and line["ts"] >= time.time() - 5 and line["s"] < 1 and summary == ask.Summary(1, 0, summary.dollars, summary.seconds, "", "")
    assert len({json.dumps(asked.body) for asked in host.requests}) == 1       # the same question with the same settings each time


def gaps(host) -> list[float]:
    return [after.at - before.at for before, after in zip(host.requests, host.requests[1:])]


def test_the_waits_grow_from_one_try_to_the_next(tmp_path, monkeypatch):
    assert ask.LONGEST_WAIT == 20
    monkeypatch.setattr(ask, "WAITS", (0.05, 0.1, 0.2, 0.4))
    with Host() as host:
        host.bend = lambda number, asked: refusal(503, "Waking up") if number < 4 else None
        ask_all(host, ONE, tmp_path / "answers.jsonl")
    for gap, least in zip(gaps(host), ask.WAITS, strict=True):
        assert least <= gap < least * 1.25 + 0.15


def test_a_host_that_says_how_long_to_wait_is_given_that_long_and_no_longer_than_the_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(ask, "LONGEST_WAIT", 0.5)
    with Host() as host:
        host.bend = lambda number, asked: [refusal(429, "Slow down", {"Retry-After": "0.3"}), refusal(503, "Slow down", {"Retry-After": "3600"}), None][number]
        ask_all(host, ONE, tmp_path / "answers.jsonl")
    first, second = gaps(host)
    assert 0.3 <= first < 0.48 and 0.5 <= second < 0.8


@pytest.mark.parametrize("status", [400, 403, 413, 422])
def test_a_refusal_of_one_question_is_not_asked_again_and_the_run_goes_on(status, tmp_path):
    jobs = ask.jobs(Questions(), 4)
    with Host() as host:
        host.bend = lambda number, asked: refusal(status, "Not this one") if "tool" in asked.body["messages"][0]["content"] and number else None
        summary = ask_all(host, sorted(jobs, key=lambda job: job.question), tmp_path / "answers.jsonl")
    assert (summary.done, summary.failed, summary.stopped) == (8, 4, "") and len(host.requests) == 12
    assert [line["err"] for line in lines(tmp_path / "answers.jsonl") if line["status"] == status] == ["Not this one"] * 4


def test_an_answer_that_did_not_come_in_time_is_not_asked_for_again_since_it_can_have_been_billed(tmp_path):
    with Host() as host:
        host.bend = lambda number, asked: time.sleep(0.6) or refusal(500, "too late") if number == 1 else None
        summary = ask_all(host, ONE * 3, tmp_path / "answers.jsonl", workers=1, timeout=0.3)
    assert [line["status"] for line in lines(tmp_path / "answers.jsonl")] == [200, 0, 200] and len(host.requests) == 3
    assert "0.3 s" in lines(tmp_path / "answers.jsonl")[1]["err"] and (summary.done, summary.failed) == (2, 1)


BROKEN = {
    "an error in its place": {"error": {"message": "The host fell over", "code": 502}}, "no choices": {"id": "gen-1"}, "an empty list of choices": {"choices": []},
    "a choice of another kind": {"choices": ["Pear"]}, "a choice with no message": {"choices": [{"finish_reason": "stop"}]},
    "an error in the choice": {"choices": [{"error": {"message": "The host fell over", "code": 502}, "message": {"content": "Pe"}}]},
    "a choice that ended in an error": {"choices": [{"finish_reason": "error", "message": {"content": "Pe"}}]},
    "a page": (200, {"Content-Type": "text/html"}, b"<html>Welcome</html>"), "half of a response": (200, {"Content-Length": "900"}, b'{"choices": [{"mess'),
}


@pytest.mark.parametrize("how", BROKEN)
def test_an_answer_that_holds_none_is_a_failure_and_never_an_empty_answer(how, tmp_path):
    with Host() as host:
        host.bend = lambda number, asked: BROKEN[how] if number else None
        host.bend = (lambda bend: lambda number, asked: bend(number, asked) if how != "half of a response" or not number else cut(host))(host.bend)
        summary = ask_all(host, ONE * 2, tmp_path / "answers.jsonl")
    bad = lines(tmp_path / "answers.jsonl")[1]
    assert (summary.done, summary.failed) == (1, 1) and bad["status"] == (502 if "error in" in how else 0)
    assert bad["err"] and "a" not in bad and len(host.requests) == (2 if how == "a page" else 6)


def cut(host):
    """An answer that states a length and is shorter than that."""
    return 200, {"Content-Length": "900", "Connection": "close"}, b'{"choices": [{"mess'


# hosts that give no token probabilities ---------------------------------------------------
def refuses_probabilities(answer):
    return lambda number, asked: answer if "logprobs" in asked.body else None


@pytest.mark.parametrize("answer", [
    refusal(400, "logprobs is not supported by this model"), refusal(404, "No endpoints found that support the parameters: logprobs, top_logprobs"),
    (422, {}, json.dumps({"detail": [{"type": "extra_forbidden", "loc": ["body", "logprobs"], "msg": "Extra inputs are not permitted"}]}).encode()),
    refusal(400, "Unsupported parameter", param="top_logprobs"), refusal(400, "Bad request"), refusal(422, "Unprocessable"), refusal(403, "No"),
])
def test_a_host_that_refuses_probabilities_is_asked_without_them_from_then_on(answer, tmp_path):
    with Host() as host:
        host.bend = refuses_probabilities(answer)
        summary = ask_all(host, ask.jobs(Questions(), 4), tmp_path / "answers.jsonl")
    assert summary.done == 12 and summary.failed == 0 and summary.stopped == ""
    assert ["logprobs" in asked.body for asked in host.requests] == [True] + [False] * 12
    assert all("top_logprobs" not in asked.body for asked in host.requests[1:]) and not any("lp" in line for line in lines(tmp_path / "answers.jsonl"))


def test_a_host_that_falls_over_a_request_for_probabilities_is_asked_without_them_in_the_end(tmp_path):
    with Host() as host:
        host.bend = refuses_probabilities(refusal(500, "Internal error"))
        summary = ask_all(host, ONE * 6, tmp_path / "answers.jsonl")
    assert summary.done == 6 and ["logprobs" in asked.body for asked in host.requests] == [True] * 5 + [False] * 6


def test_a_host_that_names_probabilities_in_a_refusal_later_on_is_asked_without_them_as_well(tmp_path):
    with Host() as host:
        host.bend = lambda number, asked: refusal(400, "logprobs are switched off") if number > 2 and "logprobs" in asked.body else None
        summary = ask_all(host, ONE * 8, tmp_path / "answers.jsonl", workers=1)
    assert summary.done == 8 and ["logprobs" in asked.body for asked in host.requests] == [True] * 4 + [False] * 5


def test_one_question_that_is_refused_for_what_it_asks_does_not_cost_the_others_their_probabilities(tmp_path):
    jobs = sorted(ask.jobs(Questions(), 3), key=lambda job: job.question != "w-tool")
    with Host() as host:
        host.bend = lambda number, asked: refusal(403, "Not this one") if "tool" in asked.body["messages"][0]["content"] else None
        summary = ask_all(host, jobs, tmp_path / "answers.jsonl")
    assert (summary.done, summary.failed) == (6, 3) and all("lp" in line for line in lines(tmp_path / "answers.jsonl") if line["status"] == 200)


# how a run goes and how it ends -----------------------------------------------------------
def test_the_first_question_goes_alone_and_then_as_many_as_there_are_workers(tmp_path):
    with Host(wait=0.1) as host:
        summary = ask_all(host, ask.jobs(Questions(), 11), tmp_path / "answers.jsonl", workers=8)
    assert summary.done == 33 and host.most_at_once == 8 and summary.seconds < 1.5
    assert host.requests[1].at - host.requests[0].at >= 0.1       # the second waited for the answer to the first


def test_a_single_worker_asks_one_question_at_a_time(tmp_path):
    with Host(wait=0.01) as host:
        assert ask_all(host, ONE * 5, tmp_path / "answers.jsonl", workers=1).done == 5 and host.most_at_once == 1
        assert ask_all(host, ONE * 6, tmp_path / "answers.jsonl", workers=0).done == 6


@pytest.mark.parametrize("status, stopped, words", [(401, "key", "Put in a key"), (402, "credit", "Add credit")])
def test_a_key_that_is_refused_or_has_no_credit_costs_one_request(status, stopped, words, tmp_path):
    with Host() as host:
        host.bend = lambda number, asked: refusal(status, "User not found.")
        summary = ask_all(host, ask.jobs(Questions(), 10), tmp_path / "answers.jsonl")
    assert len(host.requests) == 1 and (summary.done, summary.failed, summary.dollars, summary.stopped) == (0, 1, 0, stopped)
    assert words in summary.trouble and "User not found" in summary.trouble and [line["status"] for line in lines(tmp_path / "answers.jsonl")] == [status]


def test_credit_that_runs_out_in_the_middle_stops_the_run_and_keeps_what_was_paid_for(tmp_path):
    with Host(wait=0.02) as host:
        host.bend = lambda number, asked: refusal(402, "Insufficient credits") if number >= 20 else None
        summary = ask_all(host, ONE * 100, tmp_path / "answers.jsonl", workers=8)
    assert summary.stopped == "credit" and summary.done == 20 and len(host.requests) <= 20 + 8
    assert Counter(line["status"] for line in lines(tmp_path / "answers.jsonl")) == {200: 20, 402: summary.failed}


def test_a_key_that_cannot_be_one_is_never_sent(tmp_path):
    with Host() as host:
        summary = ask.run(ask.Host(host.url, "vendor/model-x", key=KEY + " " + KEY), ONE * 5, tmp_path / "answers.jsonl")
    assert host.requests == [] and summary.stopped == "key" and "did not send" in summary.trouble


WRONG = {
    "a path that is not there": (refusal(404, "Not found"), "knows no such address or model (404)"), "a page": (b"<html>Welcome</html>", "often ends in /v1"),
    "a page that takes no prompts": (refusal(405, "Method Not Allowed"), "(405)"), "a redirect": ((301, {"Location": "https://service.example/"}, b""), "redirect"),
}


@pytest.mark.parametrize("how", WRONG)
def test_a_wrong_address_is_told_at_once_and_not_twenty_times(how, tmp_path):
    answer, words = WRONG[how]
    with Service(lambda number, asked: answer) as service:
        summary = ask_all(service, ask.jobs(Questions(), 10), tmp_path / "answers.jsonl")
    assert len(service.requests) <= 2 and (summary.done, summary.failed, summary.stopped) == (0, 1, "failures") and words in summary.trouble


@pytest.mark.parametrize("url", ["http://service.example/v1", "http://127.0.0.1:{port}/v1", "vendor.example"])
def test_an_address_that_cannot_be_reached_is_told_at_once(url, tmp_path):
    with Service() as gone:
        pass
    started = time.monotonic()
    summary = ask.run(ask.Host(url.format(port=gone.port), "vendor/model-x"), ask.jobs(Questions(), 10), tmp_path / "answers.jsonl")
    assert (summary.done, summary.failed, summary.stopped) == (0, 1, "failures") and time.monotonic() - started < 1
    assert "https://" in summary.trouble or "Nothing responds" in summary.trouble


def test_twenty_questions_in_a_row_without_an_answer_end_the_run(tmp_path):
    with Host() as host:
        host.bend = lambda number, asked: refusal(400, "vendor/model-x is not a model")
        summary = ask_all(host, ONE * 100, tmp_path / "answers.jsonl")
    assert (summary.done, summary.failed, summary.stopped) == (0, 20, "failures") and len(lines(tmp_path / "answers.jsonl")) == 20
    assert summary.trouble.startswith("20 prompts in a row got no response, so the run stopped. ") and "is not a model" in summary.trouble


def test_an_answer_in_between_starts_the_count_of_failures_anew(tmp_path):
    with Host() as host:
        host.bend = lambda number, asked: refusal(400, "Not this time") if number % 19 else None
        summary = ask_all(host, ONE * 60, tmp_path / "answers.jsonl", workers=1)
    assert summary.stopped == "" and summary.failed == 60 - summary.done and summary.failed > 50


def test_a_run_that_fails_in_the_middle_ends_after_twenty_in_a_row_with_all_workers_at_it(tmp_path):
    with Host(wait=0.005) as host:
        host.bend = lambda number, asked: refusal(400, "No more") if number >= 30 else None
        summary = ask_all(host, ONE * 200, tmp_path / "answers.jsonl", workers=8)
    assert summary.stopped == "failures" and summary.done == 30
    assert 20 <= summary.failed < 20 + 2 * 8       # the last good answers can come in after the first failures


def test_a_run_can_be_stopped_from_another_thread_and_keeps_what_is_on_its_way(tmp_path):
    stop, told = threading.Event(), []
    with Host(wait=0.05) as host:
        def hear(news):
            told.append(news)
            if len(told) == 5:
                threading.Thread(target=stop.set).start()

        started = time.monotonic()
        summary = ask_all(host, ONE * 500, tmp_path / "answers.jsonl", workers=8, told=hear, stop=stop)
        assert time.monotonic() - started < 2
    assert summary.stopped == "asked" and 5 <= summary.done < 40 and summary.failed == 0
    assert summary.done == len(host.requests) == len(lines(tmp_path / "answers.jsonl"))        # no request that was paid for is lost
    assert f"{summary.done} of 500" in summary.trouble and "Start it again" in summary.trouble


def test_a_stop_ends_the_wait_between_two_tries(tmp_path, monkeypatch):
    monkeypatch.setattr(ask, "WAITS", (15, 15, 15, 15))
    stop = threading.Event()
    with Host() as host:
        host.bend = lambda number, asked: refusal(429, "Slow down")
        threading.Timer(0.2, stop.set).start()
        started = time.monotonic()
        summary = ask_all(host, ONE, tmp_path / "answers.jsonl", stop=stop)
    assert time.monotonic() - started < 1 and summary.stopped == "asked" and len(host.requests) == 1
    assert [line["status"] for line in lines(tmp_path / "answers.jsonl")] == [429]


def test_a_stop_that_comes_with_the_last_answer_stops_nothing(tmp_path):
    stop = threading.Event()
    with Host() as host:
        summary = ask_all(host, ONE * 3, tmp_path / "answers.jsonl", workers=1, stop=stop, told=lambda news: news.done == 3 and stop.set())
    assert (summary.done, summary.stopped, summary.trouble) == (3, "", "")


def test_a_run_stopped_before_it_starts_asks_nothing(tmp_path):
    stop = threading.Event()
    stop.set()
    with Host() as host:
        summary = ask_all(host, ONE, tmp_path / "answers.jsonl", stop=stop)
    assert host.requests == [] and (summary.done, summary.stopped) == (0, "asked")


def test_what_a_listener_raises_ends_the_run_and_reaches_the_caller(tmp_path):
    def hear(news):
        if news.done == 4:
            raise RuntimeError("the page is gone")

    with Host(wait=0.01) as host:
        with pytest.raises(RuntimeError, match="the page is gone"):
            ask_all(host, ONE * 100, tmp_path / "answers.jsonl", told=hear)
    assert 4 <= len(lines(tmp_path / "answers.jsonl")) <= 4 + 8 and len(host.requests) <= 4 + 8


def test_a_listener_that_raises_ends_the_run_before_another_question_goes_out(tmp_path, monkeypatch):
    """The run ends in the same step as the listener's fault. So a machine that is busy elsewhere asks no more than what was on its way."""
    end = ask._Run._end

    def late(self, *given):
        time.sleep(0.1)  # the worker that met the fault gets its next turn late
        end(self, *given)

    def hear(news):
        if news.done == 4:
            raise RuntimeError("the page is gone")

    monkeypatch.setattr(ask._Run, "_end", late)
    with Host(wait=0.01) as host:
        with pytest.raises(RuntimeError, match="the page is gone"):
            ask_all(host, ONE * 100, tmp_path / "answers.jsonl", told=hear)
    assert len(lines(tmp_path / "answers.jsonl")) <= 4 + 8 and len(host.requests) <= 4 + 8


def test_an_interrupt_from_the_keyboard_keeps_what_is_on_its_way(tmp_path):
    with Host(wait=0.05) as host:
        with pytest.raises(KeyboardInterrupt):
            ask_all(host, ONE * 200, tmp_path / "answers.jsonl", told=lambda news: news.done == 5 and _thread.interrupt_main())
        assert 5 <= len(lines(tmp_path / "answers.jsonl")) == len(host.requests) < 40


def test_the_listener_hears_of_every_line_in_the_order_of_the_file(tmp_path):
    told = []
    with Host(wait=0.005) as host:
        host.bend = lambda number, asked: refusal(400, "Not this time") if number % 7 == 3 else None
        summary = ask_all(host, ask.jobs(Questions(), 20), tmp_path / "answers.jsonl", told=told.append)
    assert [news.last for news in told] == lines(tmp_path / "answers.jsonl")
    assert [news.done + news.failed for news in told] == list(range(1, 61)) and {news.total for news in told} == {60}
    assert (told[-1].done, told[-1].failed) == (summary.done, summary.failed) and told[-1].dollars == pytest.approx(summary.dollars)
    assert summary.dollars == pytest.approx(host.billed) == pytest.approx(sum(line.get("cost", 0) for line in lines(tmp_path / "answers.jsonl")))


def test_no_questions_are_no_trouble(tmp_path):
    with Host() as host:
        summary = ask_all(host, [], tmp_path / "new" / "answers.jsonl")
    assert (summary.done, summary.failed, summary.stopped, summary.trouble) == (0, 0, "", "") and not (tmp_path / "new").exists()


# the budget -------------------------------------------------------------------------------
BILLS = {
    "as listed": dict(price=(2e-6, 6e-6)), "at full length": dict(price=(2e-6, 6e-6), long=True), "for a long hidden prompt": dict(template=600),
    "a hidden prompt at full length": dict(template=600, long=True), "more than listed": dict(price=(6e-6, 18e-6), long=True),
    "far more than listed": dict(price=(2e-5, 6e-5), long=True, template=300), "for responses alone": dict(price=(0, 6e-6), long=True),
}


@pytest.mark.parametrize("workers", [1, 8])
@pytest.mark.parametrize("known", ["with a price", "without a price"])
@pytest.mark.parametrize("how", BILLS)
def test_a_budget_is_used_and_never_passed_whatever_a_host_bills(how, known, workers, tmp_path):
    with Host(wait=0.002, **BILLS[how]) as host:
        price = ask.Price(2e-6, 6e-6) if known == "with a price" else None
        budget = 60 * ((host.template + 12) * host.price[0] + 20 * host.price[1])
        summary = ask_all(host, ask.jobs(Questions(), 200), tmp_path / "answers.jsonl", workers=workers, budget=budget, price=price)
    assert summary.stopped == "budget" and summary.done < 600 and "budget" in summary.trouble
    assert 0.5 * budget < host.billed <= budget and summary.dollars == pytest.approx(host.billed)


def test_a_budget_as_high_as_the_estimate_is_enough(tmp_path):
    jobs, price = ask.jobs(Questions(), 10), ask.Price(2e-6, 6e-6)
    with Host(price=(2e-6, 6e-6), template=68, long=True) as host:
        summary = ask_all(host, jobs, tmp_path / "answers.jsonl", budget=ask.estimate(jobs, price).dollars, price=price)
    assert (summary.done, summary.stopped) == (30, "") and host.billed <= ask.estimate(jobs, price).dollars


def test_a_call_that_may_have_been_billed_counts_against_the_budget(tmp_path):
    """The host bills every call and sends half of its answers as something nobody can read."""
    with Host(long=True, wait=0.002) as host:
        host.bend = lambda number, asked: (host.good(number, asked), (200, {}, b"<html>oh</html>"))[1] if number % 2 else None
        budget = 40 * (20 * 2e-6 + 20 * 6e-6)
        summary = ask_all(host, ask.jobs(Questions(), 100), tmp_path / "answers.jsonl", budget=budget, price=ask.Price(2e-6, 6e-6))
    assert summary.stopped == "budget" and summary.failed > 5 and summary.dollars < host.billed <= budget


def test_what_calls_without_a_bill_can_have_cost_is_told_apart_from_what_is_known(tmp_path):
    """`dollars` is what the bills said. `unsure` is the most the other calls can have cost, so the two together cover what the host billed."""
    with Host(long=True, wait=0.002) as host:
        host.bend = lambda number, asked: (host.good(number, asked), (200, {}, b"<html>oh</html>"))[1] if number % 2 else None
        summary = ask_all(host, ask.jobs(Questions(), 20), tmp_path / "answers.jsonl", price=ask.Price(2e-6, 6e-6))
    assert summary.failed > 5 and summary.unsure > 0 and summary.dollars < host.billed <= summary.dollars + summary.unsure
    with Host(long=True) as host:
        summary = ask_all(host, ask.jobs(Questions(), 5), tmp_path / "all.jsonl", price=ask.Price(2e-6, 6e-6))
    assert summary.failed == 0 and summary.unsure == 0 and summary.dollars == pytest.approx(host.billed)


def test_a_host_that_does_not_say_what_an_answer_costs_cannot_be_held_to_a_budget_without_a_price(tmp_path):
    with Host() as host:
        host.states_cost = False
        summary = ask_all(host, ONE * 10, tmp_path / "answers.jsonl", budget=5)
        assert (summary.done, summary.stopped, len(host.requests)) == (1, "budget", 1) and "Give the price" in summary.trouble
        summary = ask_all(host, ONE * 10, tmp_path / "answers.jsonl", budget=5, price=ask.Price(2e-6, 6e-6))
        assert (summary.done, summary.stopped) == (10, "")
        assert summary.dollars == pytest.approx(9 * (18 * 2e-6 + 2 * 6e-6))      # of this run alone


def test_a_model_that_costs_nothing_fits_any_budget(tmp_path):
    with Host(price=(0, 0)) as host:
        assert ask_all(host, ONE * 10, tmp_path / "answers.jsonl", budget=0.01).done == 10
        host.states_cost = False
        assert ask_all(host, ONE * 20, tmp_path / "answers.jsonl", budget=0, price=ask.Price(0, 0)).done == 20


def test_a_budget_with_no_room_for_one_question_asks_none(tmp_path):
    with Host() as host:
        summary = ask_all(host, ONE * 10, tmp_path / "answers.jsonl", budget=1e-5, price=ask.Price(2e-6, 6e-6))
    assert host.requests == [] and (summary.done, summary.dollars, summary.stopped) == (0, 0, "budget") and "$0.00001" in summary.trouble


# a run that goes on where it stopped ------------------------------------------------------
def test_a_run_that_was_stopped_goes_on_and_asks_only_what_is_missing(tmp_path):
    jobs, path = ask.jobs(Questions(), 10), tmp_path / "answers.jsonl"
    with Host() as host:
        first = ask_all(host, jobs, path, budget=12 * (18 * 2e-6 + 8 * 6e-6), price=ask.Price(2e-6, 6e-6))
        assert first.stopped == "budget" and 0 < first.done < 30
        assert len(ask.left(jobs, path)) == 30 - first.done
        told = []
        second = ask_all(host, jobs, path, told=told.append)
    assert (second.done, second.failed, second.stopped) == (30, 0, "") and len(host.requests) == 30
    assert told[0].done == first.done + 1 and {news.total for news in told} == {30}
    assert Counter(line["q"] for line in lines(path)) == {"w-fruit": 10, "w-tool": 10, "c-river": 10} and ask.left(jobs, path) == []


def test_a_question_that_failed_is_asked_again_the_next_time(tmp_path):
    jobs, path = ask.jobs(Questions(), 4), tmp_path / "answers.jsonl"
    with Host() as host:
        host.bend = lambda number, asked: refusal(400, "Not this time") if number in (3, 5) else None
        assert ask_all(host, jobs, path).failed == 2
        assert ask_all(host, jobs, path) .done == 12
    assert Counter(line["status"] for line in lines(path)) == {200: 12, 400: 2} and len(host.requests) == 14


def test_a_finished_run_asks_nothing_and_leaves_its_file_alone(tmp_path):
    path = tmp_path / "answers.jsonl"
    with Host() as host:
        ask_all(host, ONE * 3, path)
        before = path.read_bytes(), path.stat().st_mtime_ns
        summary = ask_all(host, ONE * 3, path, told=lambda news: pytest.fail("nothing was asked"))
    assert (summary.done, summary.failed, summary.dollars, summary.stopped) == (3, 0, 0, "") and len(host.requests) == 3
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before


def test_a_last_line_that_was_cut_off_is_ended_and_its_question_asked_again(tmp_path):
    path = tmp_path / "answers.jsonl"
    with Host() as host:
        ask_all(host, ONE * 3, path)
        path.write_bytes(path.read_bytes()[:-20])
        assert len(ask.left(ONE * 3, path)) == 1
        summary = ask_all(host, ONE * 3, path)
    kept = path.read_bytes().split(b"\n")
    assert summary.done == 3 and len(kept) == 5 and kept[-1] == b"" and [turn.ok for _, _, turn, _ in each_line(path)] == [True] * 3


def test_answers_to_other_questions_and_lines_that_are_none_count_for_nothing(tmp_path):
    path = tmp_path / "answers.jsonl"
    path.write_text('not a line\n[1]\n{"status": 200, "q": "w-other", "a": "x"}\n{"status": 200, "q": "w-fruit", "a": "Pear"}\n{"status": 500, "q": "w-fruit"}\n')
    assert len(ask.left(ONE * 3, path)) == 2 and len(ask.left(ONE * 3, tmp_path / "none.jsonl")) == 3


# the file ---------------------------------------------------------------------------------
def test_eight_workers_write_whole_lines_one_write_each(tmp_path, monkeypatch):
    written, write = [], os.write
    monkeypatch.setattr(ask.os, "write", lambda file, data: written.append(bytes(data)) or write(file, data))
    with Host() as host:
        host.bend = lambda number, asked: host.good(number, asked, text=f"{number} " + "pear \u68a8\n" * 2000)
        summary = ask_all(host, ONE * 160, tmp_path / "answers.jsonl", workers=8)
    assert summary.done == 160 and len(written) == 160
    assert all(data.endswith(b"\n") and data.count(b"\n") == 1 and json.loads(data) for data in written)
    assert (tmp_path / "answers.jsonl").read_bytes() == b"".join(written) and len({line["a"] for line in lines(tmp_path / "answers.jsonl")}) == 160


def test_a_line_is_in_the_file_before_anyone_hears_of_it(tmp_path):
    seen = []
    with Host() as host:
        ask_all(host, ONE * 5, tmp_path / "answers.jsonl", workers=1, told=lambda news: seen.append(len(lines(tmp_path / "answers.jsonl"))))
    assert seen == [1, 2, 3, 4, 5]


@pytest.mark.skipif(os.name != "posix", reason="only POSIX systems keep such modes")
def test_a_run_file_and_the_folders_made_for_it_are_for_their_owner_alone(tmp_path):
    mode = lambda path: stat.S_IMODE(path.stat().st_mode)
    path = tmp_path / "runs" / "one" / "answers.jsonl"
    with Host() as host:
        ask_all(host, ONE, path)
        assert (mode(path), mode(path.parent), mode(path.parent.parent)) == (0o600, 0o700, 0o700)
        path.chmod(0o644)
        ask_all(host, ONE * 2, path)
        assert mode(path) == 0o600 and mode(tmp_path) == mode(tmp_path.parent)


def test_a_place_that_cannot_be_written_to_costs_no_request(tmp_path):
    (tmp_path / "file").write_text("in the way")
    for path in (tmp_path / "file" / "answers.jsonl", tmp_path):
        with Host() as host:
            summary = ask_all(host, ONE * 3, path)
        assert host.requests == [] and (summary.done, summary.stopped) == (0, "failures") and str(path) in summary.trouble


def test_a_full_disk_ends_the_run_after_the_answers_that_fit(tmp_path, monkeypatch):
    write, written = os.write, []

    def full(file, data):
        if len(written) == 6:
            raise OSError(errno.ENOSPC, "No space left on device")
        written.append(data)
        return write(file, data)

    monkeypatch.setattr(ask.os, "write", full)
    with Host(wait=0.01) as host:
        summary = ask_all(host, ONE * 100, tmp_path / "answers.jsonl")
    assert summary.stopped == "failures" and "No space left on device" in summary.trouble and summary.done == 6 == len(lines(tmp_path / "answers.jsonl"))
    assert len(host.requests) <= 6 + 8


# the key ----------------------------------------------------------------------------------
def test_the_key_is_in_nothing_a_run_shows_writes_or_returns(tmp_path, capfd, caplog):
    caplog.set_level(0)
    told, host = [], ask.Host("https://service.example/v1", "vendor/model-x", "alpha", KEY)
    assert not shown_of(KEY, repr(host)) and not shown_of(KEY, str(host))
    with Host() as service:
        service.bend = lambda number, asked: refusal(400, f"bad {KEY} in {asked.header('Authorization')}") if number % 2 else None
        summary = ask_all(service, ONE * 20, tmp_path / "answers.jsonl", told=told.append)
    out, err = capfd.readouterr()
    for text in (repr(summary), repr(told), (tmp_path / "answers.jsonl").read_text(), out, err, caplog.text):
        assert not shown_of(KEY, text)
    assert summary.failed == 10 and "[key]" in summary.trouble


def test_a_question_a_host_repeats_in_a_refusal_is_not_written_beside_it(tmp_path):
    with Host() as host:
        host.bend = lambda number, asked: refusal(400, "cannot take " + asked.body["messages"][0]["content"]) if number else None
        ask_all(host, ONE * 2, tmp_path / "answers.jsonl")
    assert lines(tmp_path / "answers.jsonl")[1]["err"] == "cannot take [prompt]"


def test_an_answer_that_is_cut_in_the_middle_is_asked_for_again(tmp_path):
    with Host() as good:
        def serve(connection, raw):
            if len(raw.requests) == 2:
                connection.sendall(b'HTTP/1.1 200 OK\r\nContent-Length: 900\r\n\r\n{"choices"')
                return
            answer = json.dumps({"choices": [{"message": {"content": "Pear"}}]}).encode()
            connection.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n%b" % (len(answer), answer))

        with Raw(serve) as raw:
            summary = ask.run(ask.Host(raw.url, "vendor/model-x"), ONE * 2, tmp_path / "answers.jsonl")
    assert good.requests == [] and summary.done == 2 and len(raw.requests) == 3
