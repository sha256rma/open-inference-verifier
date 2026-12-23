"""Odd files, odd settings and a busy cache: each is refused or passed over where it is found,
with a message that says where, and the rest of the program carries on."""
import dataclasses
import html
import inspect
import json
import math
import os
import re
import shutil
import signal
import sqlite3
import stat
import subprocess
import sys
import threading
import time
from concurrent.futures import Future
from concurrent.futures.process import BrokenProcessPool

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from conftest import AUDIT_RULES, DECOY_SECRETS, PLAIN_SECRETS, build_audit_world, line, make_proxy_db, write_jsonl
from helpers import Maker, make_reference, turns
from oiv import cli, pipeline, store as store_module
from oiv.config import ConfigError, ReferenceConfig, Source, load_config
from oiv.mechanisms.first_token import FirstToken
from oiv.pipeline import Workspace, load_reference
from oiv.references import folder, probe_runs as reference_runs
from oiv.references.model import Answer, answers_digest
from oiv.rules.model import parse_rules
from oiv.sessions import proxy_db
from oiv.sessions.probe_runs import discover, load_turns, read_page
from oiv.store import Store
from oiv.studio.app import create_app


def requests(answers):
    out = {}
    for a in answers:
        if a.first_token is not None:
            out.setdefault(a.question, []).append(a.first_token)
    return out


# the rules file -------------------------------------------------------------------------
RULE = '[[rule]]\nname = "x"\nmechanism = "token-count"\n'


@pytest.mark.parametrize("text, reason", [
    ("[result]\nlabel_at = 0\n", r"\[result\]: label_at must be a number above 0, found 0"),
    ("[result]\nlabel_at = -3\n", r"\[result\]: label_at must be a number above 0, found -3"),
    ('[result]\nlabel_at = "3"\n', r"\[result\]: label_at must be a number above 0, found '3'"),
    ("[result]\nlabel_at = true\n", r"\[result\]: label_at must be a number above 0, found True"),
    ("[result]\nlabel_at = nan\n", r"\[result\]: label_at must be a number above 0, found nan"),
    ("[result]\ncap = -5\n", r"\[result\]: cap must be a number above 0, found -5"),
    ("[result]\ncap = 0.0\n", r"\[result\]: cap must be a number above 0, found 0.0"),
    ("[result]\ncap = inf\n", r"\[result\]: cap must be a number above 0, found inf"),
    ('[result]\ncap = "high"\n', r"\[result\]: cap must be a number above 0, found 'high'"),
])
def test_a_label_line_or_a_cap_that_is_not_a_number_above_zero_is_refused(text, reason):
    with pytest.raises(ValueError, match=reason):
        parse_rules(text)


@pytest.mark.parametrize("tests", ['"t1"', "[1, 2]", "true", '{ min = "t1" }'])
def test_tests_that_are_not_a_list_of_names_are_refused(tests):
    with pytest.raises(ValueError, match=r"rule 'x': tests must be a list of test names, as in tests = \[\"t1\"\], found "):
        parse_rules(RULE + f"[rule.when]\ntests = {tests}\n")


def test_a_list_of_test_names_is_still_read():
    assert parse_rules(RULE + '[rule.when]\ntests = ["t1", "t3"]\n').rules[0].when.tests == ("t1", "t3")
    assert parse_rules(RULE + "[rule.when]\ntests = []\n").rules[0].when.tests == ()


@pytest.mark.parametrize("value", ['"yes"', "1", '["true"]'])
def test_probabilities_that_are_not_true_or_false_are_refused(value):
    with pytest.raises(ValueError, match=r"rule 'x': probabilities must be true or false, found "):
        parse_rules(RULE + f"[rule.when]\nprobabilities = {value}\n")


@pytest.mark.parametrize("text, name", [
    ('[[rules]]\nname = "x"\nmechanism = "token-count"\n', "rules"),
    (RULE + "[results]\nlabel_at = 3\n", "results"),
    ("label_at = 3\n" + RULE, "label_at"),
    ('[[rules]]\nname = "x"\nmechanism = "token-count"\n[results]\nlabel_at = 3\n', "results"),
])
def test_a_name_at_the_top_of_a_rules_file_that_is_not_known_is_refused(text, name):
    with pytest.raises(ValueError, match=f"unknown name '{name}' at the top of the file.*result.*rule"):
        parse_rules(text)


@pytest.mark.parametrize("text, written", [
    ('[rule]\nname = "x"\nmechanism = "token-count"\n', r"\[\[rule\]\]"),
    ('rule = "x"\n', r"\[\[rule\]\]"),
    (RULE + "[[result]]\nlabel_at = 3\n", r"\[result\]"),
    ("result = 3\n" + RULE, r"\[result\]"),
])
def test_a_rule_or_a_result_written_as_the_wrong_kind_of_table_is_refused(text, written):
    with pytest.raises(ValueError, match=written):
        parse_rules(text)


@pytest.mark.parametrize("span", ['{ min = "5" }', "{ max = true }", "{ min = 1, max = [9] }", "{ min = nan }"])
def test_a_range_whose_ends_are_not_numbers_is_refused(span):
    with pytest.raises(ValueError, match=r"rule 'x': prompt_tokens takes min and max, as in prompt_tokens = \{ min = 1, max = 9 \}"):
        parse_rules(RULE + f"[rule.when]\nprompt_tokens = {span}\n")


# first-token probabilities --------------------------------------------------------------
def top_token(reference, question):
    return next(iter(next(a for a in reference.run.answers if a.question == question).first_token))


def relisted(answers, question, change):
    """The answers with `change` applied to the first-token list of every request for one question."""
    return [Answer(a.question, a.text, a.prompt_tokens, change(dict(a.first_token))) if a.question == question else a
            for a in answers]


def giving(token, value):
    return lambda listed: {**listed, token: value}


def dropping(token):
    return lambda listed: {t: v for t, v in listed.items() if t != token}


NOT_NUMBERS = [-math.inf, math.inf, math.nan, None, True, "0.5"]


@pytest.mark.parametrize("value", [-math.inf, math.inf])
def test_an_infinite_log_probability_in_an_honest_run_no_longer_turns_a_differing_session_into_a_match(value):
    other = requests(Maker(tilt=0.3).answers(8, seed=34))
    assert FirstToken(make_reference()).score(other).outcome == "differs"
    reference = make_reference()
    reference.honest[0].answers = relisted(reference.honest[0].answers, "t1-fruit", giving(top_token(reference, "t1-fruit"), value))
    result = FirstToken(reference).score(other)
    assert math.isfinite(result.mark) and math.isfinite(result.value) and all(math.isfinite(h) for h in result.detail["honest"])
    assert result.outcome == "differs" and result.value > result.mark


@pytest.mark.parametrize("value", NOT_NUMBERS)
def test_in_an_honest_run_a_log_probability_that_is_no_finite_number_reads_as_a_token_not_listed(value):
    listed, unlisted = make_reference(), make_reference()
    top = top_token(listed, "t1-fruit")
    listed.honest[0].answers = relisted(listed.honest[0].answers, "t1-fruit", giving(top, value))
    unlisted.honest[0].answers = relisted(unlisted.honest[0].answers, "t1-fruit", dropping(top))
    cand = requests(Maker().answers(8, seed=32))
    odd, plain = FirstToken(listed).score(cand), FirstToken(unlisted).score(cand)
    assert odd.detail["honest"] == plain.detail["honest"] and odd.mark == plain.mark and math.isfinite(odd.mark)
    assert odd.mark != FirstToken(make_reference()).score(cand).mark  # the run still counts, as one that lists less


@pytest.mark.parametrize("value", NOT_NUMBERS)
def test_in_a_session_a_log_probability_that_is_no_finite_number_reads_as_a_token_not_listed(value):
    reference = make_reference()
    mechanism, top = FirstToken(reference), top_token(reference, "t1-fruit")
    answers = Maker().answers(8, seed=33)
    odd, plain = relisted(answers, "t1-fruit", giving(top, value)), relisted(answers, "t1-fruit", dropping(top))
    expected = mechanism.score(requests(plain))
    assert math.isfinite(expected.value) and expected.value != mechanism.score(requests(answers)).value
    scored = mechanism.score(requests(odd))
    assert (scored.value, scored.mark, scored.outcome) == (expected.value, expected.mark, expected.outcome)
    state = mechanism.new_state()
    for turn in turns(odd):
        state.add(turn)
    assert state.result().value == pytest.approx(expected.value, abs=1e-12) and state.result().mark == expected.mark
    windowed = mechanism.new_state(window=len(odd))
    for turn in turns(odd):
        windowed.add(turn)
    assert windowed.result().value == pytest.approx(expected.value, abs=1e-12)


def test_in_a_reference_an_infinite_log_probability_reads_as_a_token_not_listed():
    reference, plain = make_reference(), FirstToken(make_reference())
    reference.run.answers = relisted(reference.run.answers, "t1-fruit", giving("zzz", math.inf))
    mechanism = FirstToken(reference)
    assert "zzz" not in mechanism.reference_values("t1-fruit")
    assert mechanism.half_baseline == plain.half_baseline and all(math.isfinite(b) for b in mechanism.half_baseline)
    cand = requests(Maker().answers(8, seed=33))
    assert (mechanism.score(cand).value, mechanism.score(cand).mark) == (plain.score(cand).value, plain.score(cand).mark)


def test_minus_infinity_in_a_reference_does_not_make_its_own_baseline_infinite():
    def sometimes(reference, extra):
        seen = 0
        out = []
        for a in reference.run.answers:
            if a.question == "t1-fruit":
                seen += 1
                listed = {**a.first_token, **extra, **({"half": math.log(0.2)} if seen % 2 else {})}
                a = Answer(a.question, a.text, a.prompt_tokens, listed)
            out.append(a)
        reference.run.answers = out
        return reference

    odd, plain = FirstToken(sometimes(make_reference(), {"zzz": -math.inf})), FirstToken(sometimes(make_reference(), {}))
    assert all(math.isfinite(b) for b in odd.half_baseline) and odd.half_baseline == plain.half_baseline
    result = odd.score(requests(Maker().answers(8, seed=33)))
    assert math.isfinite(result.mark) and math.isfinite(result.value)


def test_a_log_probability_too_large_to_be_one_does_not_stop_a_reference_from_being_read():
    reference = make_reference()
    reference.run.answers = relisted(reference.run.answers, "t1-fruit", giving("zzz", 800.0))
    assert FirstToken(reference).reference_values("t1-fruit")["zzz"] == 800.0


def without_probabilities(reference, keep=()):
    for run in reference.honest:
        run.answers = [a if a.question in keep else Answer(a.question, a.text, a.prompt_tokens, None) for a in run.answers]
    return reference


def test_honest_runs_without_probabilities_give_a_small_session_the_mark_of_no_honest_runs():
    cand = requests(Maker().answers(2, seed=5000))
    bare = FirstToken(make_reference(honest=0))
    none = bare.score(cand)
    assert none.detail["drawn"] and none.mark > 3 * max(bare.half_baseline)  # the same-sized draws are what set this mark
    stripped = FirstToken(without_probabilities(make_reference(honest=3))).score(cand)
    assert stripped.mark == none.mark
    assert stripped.detail["drawn"] == none.detail["drawn"] and stripped.detail["honest"] == []
    assert stripped.detail["baseline"] == none.detail["baseline"] == "halves"


def test_honest_runs_with_probabilities_for_other_questions_give_the_mark_of_no_honest_runs():
    cand = {"t1-fruit": requests(Maker().answers(2, seed=5001))["t1-fruit"]}
    none = FirstToken(make_reference(honest=0)).score(cand)
    elsewhere = FirstToken(without_probabilities(make_reference(honest=3), keep=("t4-digits",))).score(cand)
    assert elsewhere.mark == none.mark and elsewhere.detail["drawn"] == none.detail["drawn"]
    assert elsewhere.detail["baseline"] == "halves"


# the cache ------------------------------------------------------------------------------
def held_cache(path, monkeypatch):
    """A cache with 50 kept values that another copy of the program is in the middle of writing to."""
    first = Store(path)
    for i in range(50):
        first.put("replay", f"s{i}", "f", {"i": i})
    busy = sqlite3.connect(path)
    busy.execute("BEGIN EXCLUSIVE")
    monkeypatch.setattr(store_module, "WAIT", 0.2, raising=False)
    return busy


def kept_values(path) -> int:
    store = Store(path)
    return sum(store.get("replay", f"s{i}", "f") == {"i": i} for i in range(50))


def test_a_cache_that_another_copy_is_writing_to_is_never_deleted(tmp_path, monkeypatch):
    path = tmp_path / "oiv.sqlite"
    busy = held_cache(path, monkeypatch)
    before = os.stat(path).st_ino
    with pytest.raises(RuntimeError, match="[Aa]nother copy of the program is using the cache") as refused:
        Store(path)
    assert str(path) in str(refused.value) and "\n" not in str(refused.value)
    assert os.stat(path).st_ino == before
    busy.rollback()
    busy.close()
    assert kept_values(path) == 50


def test_a_command_says_in_one_line_that_another_copy_is_using_the_cache(tmp_path, monkeypatch, capsys):
    config = tmp_path / "config.toml"
    config.write_text(f'[studio]\ncache = "{tmp_path}/cache"\n', encoding="utf-8")
    busy = held_cache(tmp_path / "cache" / "oiv.sqlite", monkeypatch)
    assert cli.main(["replay", "--config", str(config), "--workers", "0"]) == 1
    error = capsys.readouterr().err
    assert error.count("\n") == 1 and "nother copy of the program is using the cache" in error and "Traceback" not in error
    busy.rollback()
    busy.close()
    assert kept_values(tmp_path / "cache" / "oiv.sqlite") == 50


def test_a_cache_file_that_is_not_a_database_still_starts_over(tmp_path):
    path = tmp_path / "oiv.sqlite"
    path.write_bytes(b"not a database at all, and long enough to be read as a full header by sqlite" * 4)
    store = Store(path)
    store.put("replay", "abc", "v1", {"n": 1})
    assert Store(path).get("replay", "abc", "v1") == {"n": 1}


def test_a_cache_that_cannot_be_opened_for_another_reason_is_left_where_it_is(tmp_path, monkeypatch):
    path = tmp_path / "oiv.sqlite"
    Store(path).put("replay", "abc", "v1", {"n": 1})
    kept = path.read_bytes()

    def refuse(*args, **kwargs):
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(store_module.sqlite3, "connect", refuse)
    with pytest.raises(RuntimeError) as refused:
        Store(path)
    assert str(refused.value) == unusable(path, "disk I/O error") and path.read_bytes() == kept


# a cache that is damaged ----------------------------------------------------------------
def spoil(path, pages="every page but the first") -> int:
    """Writes junk over pages of a cache file and returns the file's size. The first hundred
    bytes are never touched, so the file still reads as a database."""
    data = bytearray(path.read_bytes())
    size = int.from_bytes(data[16:18], "big")
    size, count = (65536 if size == 1 else size), len(data) // (65536 if size == 1 else size)
    junk = bytes((7 * i + 13) % 251 for i in range(size))
    assert count >= 3, "the cache is too small to have pages in the middle"
    if pages == "the first page past its header":
        data[100:size] = junk[100:]
    else:
        spoiled = range(1, count) if pages == "every page but the first" else [count // 2]
        for number in spoiled:
            data[number * size:(number + 1) * size] = junk
    path.write_bytes(bytes(data))
    return len(data)


def damaged(path, pages="every page but the first") -> int:
    """A real cache with 300 kept values, then junk over some of its pages."""
    store = Store(path)
    for i in range(300):
        store.put("summary", f"key-{i:03d}", "f", {"text": "x" * 900, "i": i})
    store._db.close()
    return spoil(path, pages)


def sound(path) -> bool:
    with sqlite3.connect(path) as db:
        return db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]


def test_a_damaged_cache_met_at_open_is_started_over(tmp_path):
    path = tmp_path / "oiv.sqlite"
    before = damaged(path, "the first page past its header")
    store = Store(path)
    assert path.stat().st_size < before and store.keys("summary") == []
    store.put("replay", "abc", "v1", {"n": 1})
    assert Store(path).get("replay", "abc", "v1") == {"n": 1} and sound(path)


LATER = {
    "a read": lambda store: store.get("summary", "key-150", "f"),
    "a list of what is kept": lambda store: store.keys("summary"),
    "a write": lambda store: store.put("summary", "key-150", "f", {"new": 1}),
    "a row dropped": lambda store: store.drop("summary", "key-150"),
}


@pytest.mark.parametrize("met_by", LATER)
def test_a_damaged_cache_met_after_open_is_started_over_there(tmp_path, met_by):
    path = tmp_path / "oiv.sqlite"
    before = damaged(path)
    store = Store(path)
    assert path.stat().st_size == before  # nothing at open gave the damage away
    assert not LATER[met_by](store)  # nothing is found, and nothing is raised
    assert path.stat().st_size < before and sound(path)
    assert store.keys("summary") == (["key-150"] if met_by == "a write" else [])  # the write was done again on the new file
    store.put("replay", "abc", "v1", {"n": 1})
    assert store.get("replay", "abc", "v1") == {"n": 1} and Store(path).get("replay", "abc", "v1") == {"n": 1}


def test_damage_on_one_page_is_met_by_the_read_that_reaches_it(tmp_path):
    path = tmp_path / "oiv.sqlite"
    before = damaged(path, "one page in the middle")
    store = Store(path)
    read = [store.get("summary", f"key-{i:03d}", "f") for i in range(300)]
    assert None in read  # some read reached the page
    met = read.index(None)
    assert all(value == {"text": "x" * 900, "i": i} for i, value in enumerate(read[:met])) and not any(read[met:])
    assert path.stat().st_size < before and sound(path)


@pytest.mark.parametrize("left", ["""'{"n": 1'""", "CAST(x'ff7b226e223a20317d' AS TEXT)"], ids=["cut short", "bytes that are no text"])
def test_a_kept_value_that_no_longer_reads_is_worked_out_again(tmp_path, left):
    path = tmp_path / "oiv.sqlite"
    store = Store(path)
    store.put("replay", "abc", "v1", {"n": 1})
    store.put("replay", "other", "v1", {"n": 5})
    with sqlite3.connect(path) as db:  # what damage inside a page leaves, where sqlite itself finds nothing wrong
        db.execute(f"UPDATE kept SET value = {left} WHERE key = 'abc'")
    assert store.get("replay", "abc", "v1") is None and store.get("replay", "other", "v1") == {"n": 5}
    store.put("replay", "abc", "v1", {"n": 2})
    assert store.get("replay", "abc", "v1") == {"n": 2}


def test_a_command_starts_a_damaged_cache_over_and_carries_on(world, capsys):
    config, cache = tiny(world), world / "cache" / "oiv.sqlite"
    assert cli.main(["replay", "--config", str(config), "--workers", "0"]) == 0
    first = capsys.readouterr().out.splitlines()
    assert "Replayed 2 sessions" in first[1] and kept_replays(cache) == 2
    spoil(cache)
    assert cli.main(["replay", "--config", str(config), "--workers", "0"]) == 0
    second = capsys.readouterr()
    assert second.err == "" and "Replayed 2 sessions" in second.out.splitlines()[1]
    assert [first[0], *first[2:]] == [second.out.splitlines()[0], *second.out.splitlines()[2:]]
    assert sound(cache) and kept_replays(cache) == 2


# a cache that cannot be used ------------------------------------------------------------
def unusable(path, words) -> str:
    """The one line a command and the studio say of a cache that cannot be used."""
    return (f"The cache at {path} could not be used ({words}). Mend that and start again, or delete the file, "
            "since everything in it can be worked out again.")


def test_a_cache_that_cannot_be_opened_ends_a_command_in_one_line_that_names_it(world, capsys):
    config, cache = tiny(world), world / "cache" / "oiv.sqlite"
    cache.mkdir(parents=True)  # a folder where the cache file is meant to be
    assert cli.main(["replay", "--config", str(config), "--workers", "0"]) == 1
    printed = capsys.readouterr()
    assert printed.err == unusable(cache, "unable to open database file") + "\n" and printed.out == ""
    assert cache.is_dir()


def test_a_cache_folder_that_cannot_be_made_ends_a_command_in_one_line_that_names_the_cache(world, capsys):
    config, cache = tiny(world), world / "cache" / "oiv.sqlite"
    (world / "cache").write_text("a file where the cache folder is meant to be", encoding="utf-8")
    assert cli.main(["replay", "--config", str(config), "--workers", "0"]) == 1
    printed = capsys.readouterr()
    words = re.fullmatch(re.escape(unusable(cache, "WORDS")).replace("WORDS", "(.+)") + "\n", printed.err)
    assert words and "Errno" not in words.group(1) and str(world) not in words.group(1) and printed.out == ""
    assert (world / "cache").read_text(encoding="utf-8") == "a file where the cache folder is meant to be"


@pytest.mark.skipif(os.name == "nt" or getattr(os, "geteuid", lambda: 1)() == 0, reason="needs a folder its owner cannot write to")
def test_a_cache_folder_that_cannot_be_written_ends_a_command_in_one_line_when_the_first_write_comes(world, capsys):
    config, cache = tiny(world), world / "cache" / "oiv.sqlite"
    Store(cache)._db.close()  # the cache an earlier run left
    os.chmod(cache.parent, 0o500)
    try:
        status = cli.main(["replay", "--config", str(config), "--workers", "0"])
    finally:
        os.chmod(cache.parent, 0o700)
    printed = capsys.readouterr()
    assert status == 1 and printed.out == ""
    assert printed.err == unusable(cache, "attempt to write a readonly database") + "\n"


class FullAt:
    """A cache whose disk fills up when a value of one kind is written, the way a disk does in
    the middle of a run. Everything else goes to the real file."""

    def __init__(self, db, kind):
        self._db, self._kind = db, kind

    def execute(self, sql, *given):
        if sql.startswith("INSERT") and given and given[0][0] == self._kind:
            error = sqlite3.OperationalError("database or disk is full")
            error.sqlite_errorcode, error.sqlite_errorname = sqlite3.SQLITE_FULL, "SQLITE_FULL"
            raise error
        return self._db.execute(sql, *given)

    def commit(self):
        return self._db.commit()

    def rollback(self):
        return self._db.rollback()

    def close(self):
        return self._db.close()


def full_at(monkeypatch, kind):
    opened = Store._open
    monkeypatch.setattr(Store, "_open", lambda self: FullAt(opened(self), kind))


@pytest.mark.parametrize("kind, kept", [("summary", 0), ("replay", 0)])
def test_a_disk_that_fills_up_in_the_middle_of_a_run_ends_the_command_in_one_line(world, monkeypatch, capsys, kind, kept):
    config, cache = tiny(world), world / "cache" / "oiv.sqlite"
    full_at(monkeypatch, kind)
    assert cli.main(["replay", "--config", str(config), "--workers", "0"]) == 1
    printed = capsys.readouterr()
    assert printed.err == unusable(cache, "database or disk is full") + "\n" and printed.out == ""
    assert kept_replays(cache) == kept


def test_a_cache_another_copy_takes_hold_of_in_the_middle_of_a_run_is_said_the_same_way(tmp_path, monkeypatch):
    path = tmp_path / "oiv.sqlite"
    store = Store(path)
    store.put("replay", "abc", "v1", {"n": 1})
    monkeypatch.setattr(store_module, "WAIT", 0.2, raising=False)
    store = Store(path)  # opened with the short wait
    busy = sqlite3.connect(path)
    busy.execute("BEGIN EXCLUSIVE")
    try:
        for work in (lambda: store.put("replay", "abc", "v2", {"n": 2}), lambda: store.get("replay", "abc", "v1")):
            with pytest.raises(store_module.CacheBusy, match="[Aa]nother copy of the program is using the cache") as refused:
                work()
            assert str(path) in str(refused.value) and "\n" not in str(refused.value)
    finally:
        busy.rollback()
        busy.close()
    assert store.get("replay", "abc", "v1") == {"n": 1}  # nothing was deleted, and the store works again
    Store(path).put("replay", "other", "v1", {"n": 3})  # and it holds on to nothing that keeps another copy from writing


def test_the_studio_says_of_a_cache_that_cannot_be_opened_what_a_command_says(world, capsys):
    config, cache = tiny(world), world / "cache" / "oiv.sqlite"
    cache.mkdir(parents=True)
    assert cli.main(["replay", "--config", str(config), "--workers", "0"]) == 1
    said = capsys.readouterr().err.strip()
    text = notice(start(config))
    assert said == unusable(cache, "unable to open database file") and said in text and "The cache could not be used" in text
    assert "config file could not" not in text and "rules file" not in text and "OperationalError" not in text


def test_the_studio_says_of_a_disk_that_fills_up_while_it_replays_what_a_command_says(world, monkeypatch):
    config, cache = tiny(world), world / "cache" / "oiv.sqlite"
    full_at(monkeypatch, "replay")
    text = notice(start(config))
    assert unusable(cache, "database or disk is full") in text and "The cache could not be used" in text
    assert "replaying them stopped" not in text and "OperationalError" not in text


# worker processes that are gone -----------------------------------------------------------
GONE = ("A worker process stopped before its work was done. {} of {} sessions were replayed and kept. "
        "Run the command again to carry on from there, with a smaller --workers if memory was short.\n")


class WorkersGone:
    """Stands in for the pool of worker processes. The first replay is done, and then a worker is ended from outside."""

    def __init__(self, *_, **__):
        self._processes, self._given = {}, 0

    def submit(self, work, *job):
        future = Future()
        self._given += 1
        if self._given == 1:
            future.set_result(work(*job))
        else:
            gone = BrokenProcessPool("A process in the process pool was terminated abruptly while the future was running or pending.")
            threading.Timer(0.2, future.set_exception, [gone]).start()
        return future

    def shutdown(self, wait=True, cancel_futures=False):
        pass


def test_a_worker_that_is_gone_ends_the_replay_in_one_line_and_the_next_run_carries_on(world, monkeypatch, capsys):
    config, cache = tiny(world), world / "cache" / "oiv.sqlite"
    with monkeypatch.context() as patched:
        patched.setattr(pipeline, "ProcessPoolExecutor", WorkersGone)
        assert cli.main(["replay", "--config", str(config), "--workers", "2"]) == 1
    printed = capsys.readouterr()
    assert printed.err == GONE.format(1, 2) and printed.out == "" and kept_replays(cache) == 1
    assert cli.main(["replay", "--config", str(config), "--workers", "0"]) == 0
    assert "Replayed 1 sessions" in capsys.readouterr().out and kept_replays(cache) == 2


# session files: what the cache keeps and when it is read again ----------------------------
ALPHA = "wl_node-a_alpha"


def past(world, **changes):
    base = dict(name="past", runs=world / "runs", questions=world / "questions.json", routes=world / "routes.json",
                proxy_db=world / "state" / "proxy.db", model="model-x", via=None, settings={})
    base.update(changes)
    return Source(**base)


def by_route(sessions):
    return {s.route: s for s in sessions}


def kept_rows(path) -> str:
    return " ".join(row[0] for row in sqlite3.connect(path).execute("SELECT value FROM kept"))


def test_a_changed_routes_file_is_read_again_without_a_restart(world, tmp_path):
    store = Store(tmp_path / "cache" / "oiv.sqlite")
    assert by_route(discover(past(world), store))[ALPHA].route_info["group"] == "approved"
    routes = json.loads((world / "routes.json").read_text(encoding="utf-8"))
    routes["wl:node-a:alpha"].update(group="moved to another group", node="https://node-b.example")
    (world / "routes.json").write_text(json.dumps(routes), encoding="utf-8")
    for _ in range(2):  # read afresh, then taken from the cache under the new stamp
        info = by_route(discover(past(world), store))[ALPHA].route_info
        assert (info["group"], info["node"]) == ("moved to another group", "https://node-b.example")
    assert "moved to another group" in kept_rows(tmp_path / "cache" / "oiv.sqlite")


def test_a_changed_question_file_is_read_again_without_a_restart(world, tmp_path):
    store = Store(tmp_path / "cache" / "oiv.sqlite")
    first = by_route(discover(past(world), store))[ALPHA]
    assert first.samples[0]["prompt"] == load_turns(first)[0].prompt == "Name one fruit. One word."
    questions = json.loads((world / "questions.json").read_text(encoding="utf-8"))
    questions["tests"]["t1"]["questions"][0]["text"] = "Name one fruit you have seen."
    questions["tests"]["t1"]["max_tokens"] = 24
    (world / "questions.json").write_text(json.dumps(questions), encoding="utf-8")
    again = by_route(discover(past(world), store))[ALPHA]
    assert again.samples[0]["prompt"] == "Name one fruit you have seen."
    assert (load_turns(again)[0].prompt, load_turns(again)[0].settings["max_tokens"]) == ("Name one fruit you have seen.", 24)
    assert read_page(again, 0, 1)[0][0].prompt == "Name one fruit you have seen."


@pytest.mark.parametrize("name, what", [("routes.json", "routes"), ("questions.json", "question")])
def test_a_side_file_that_cannot_be_read_is_refused_by_its_path(world, name, what):
    (world / name).write_text('{"cut": ', encoding="utf-8")
    with pytest.raises(ConfigError, match=f"source 'past': the {what} file .* could not be read") as refused:
        discover(past(world))
    assert str(world / name) in str(refused.value) and "\n" not in str(refused.value)


def test_a_renamed_source_gives_its_cached_sessions_the_new_name(world, tmp_path):
    store = Store(tmp_path / "cache" / "oiv.sqlite")
    old = discover(past(world), store)
    new = discover(past(world, name="renamed"), store)
    assert {s.source for s in new} == {"renamed"}
    assert [s.id for s in new] == [s.id for s in discover(past(world, name="renamed"))] != [s.id for s in old]


def test_a_source_pointed_one_folder_up_gives_its_cached_sessions_their_new_tag(world, tmp_path):
    store = Store(tmp_path / "cache" / "oiv.sqlite")
    assert {s.tag for s in discover(past(world, runs=world / "runs" / "audit1"), store)} == {None}
    wide = discover(past(world), store)
    assert {s.tag for s in wide} == {"audit1"} and [s.id for s in wide] == [s.id for s in discover(past(world))]


def test_route_details_kept_under_a_secrets_name_are_masked_in_memory_and_in_the_cache(tmp_path):
    root = build_audit_world(tmp_path / "w")
    config = load_config(root / "config.toml")
    store = Store(config.cache / "oiv.sqlite")
    fresh = [s for s in discover(config.sources[0], store) if s.route == "wl_node_same0"]
    cached = [s for s in discover(config.sources[0], store) if s.route == "wl_node_same0"]
    assert len(fresh) == len(cached) == 3
    for session in fresh + cached:
        info = session.route_info
        assert info["api_key"] == "[redacted]" and PLAIN_SECRETS[1] not in json.dumps(dataclasses.asdict(session), default=str)
        assert (info["key"], info["node"], info["upstream"], info["endpoint"], info["model_path"], info["group"]) == (
            "wl:node:same0", "https://node.example", "https://hub.example/api/v1", "same0", "wl:node:same0", "approved")
    assert "wl:node:same0" in kept_rows(config.cache / "oiv.sqlite")
    assert PLAIN_SECRETS[1] not in kept_rows(config.cache / "oiv.sqlite")
    assert PLAIN_SECRETS[1].encode() not in (config.cache / "oiv.sqlite").read_bytes()


def test_names_a_host_reported_are_masked_before_they_are_counted_or_kept(world, tmp_path):
    secrets = [DECOY_SECRETS[2], "sk-or-v1-anotherdecoyanotherdecoy"]
    write_jsonl(world / "runs" / "audit1" / "odd_names.jsonl", [
        {**line("t1-fruit", "Pear", ts=6000.0 + i, provider=f"hub:{secret}"), "model": f"vendor/{secret}", "t": f"t1 {secret}"}
        for i, secret in enumerate(secrets)])
    store = Store(tmp_path / "cache" / "oiv.sqlite")
    fresh = by_route(discover(past(world, model=None), store))["odd_names"]
    cached = by_route(discover(past(world, model=None), store))["odd_names"]
    for session in (fresh, cached):
        assert session.providers == {"hub:[redacted]": 2} and session.models == {"vendor/[redacted]": 2}
        assert session.tests == {"t1 [redacted]": 2} and session.claimed_model == "vendor/[redacted]"
    rows = kept_rows(tmp_path / "cache" / "oiv.sqlite")
    assert "odd_names" in rows and not any(secret in rows for secret in secrets) and "sk-or-" not in rows


# a session's digest -----------------------------------------------------------------------
def test_a_session_file_that_is_a_run_of_the_reference_has_that_runs_digest(tmp_path):
    root = build_audit_world(tmp_path / "w")
    config = load_config(root / "config.toml")
    reference = load_reference(config.references[0])
    sessions = discover(config.sources[0])
    (own,) = [s for s in sessions if s.tag == "ref"]
    assert own.digest == reference.run.digest and len(own.digest) == 64
    honest = sorted(s.digest for s in sessions if (s.tag or "").startswith("self"))
    assert honest == sorted(run.digest for run in reference.honest) and len(set(honest)) == 5
    assert len({s.digest for s in sessions}) == len(sessions)
    store = Store(config.cache / "oiv.sqlite")
    discover(config.sources[0], store)
    assert {s.id: s.digest for s in discover(config.sources[0], store)} == {s.id: s.digest for s in sessions}


def test_a_failed_line_between_answers_does_not_change_the_digest(world):
    path = world / "runs" / "audit1" / f"{ALPHA}.jsonl"
    before = by_route(discover(past(world)))[ALPHA].digest
    assert before == answers_digest([("t1-fruit", "Pear"), ("t1-tool", "Rake."), ("t3-rivers", " Rivers carry silt to the sea")])
    lines = path.read_text(encoding="utf-8").splitlines()
    assert json.loads(lines[2])["status"] == 429
    path.write_text("\n".join([lines[0], json.dumps(line("t1-tool", "", status=429, ts=1000.5)), *lines[1:]]) + "\n", encoding="utf-8")
    assert by_route(discover(past(world)))[ALPHA].digest == before
    path.write_text("\n".join([lines[0], lines[1], lines[3]]) + "\n", encoding="utf-8")
    assert by_route(discover(past(world)))[ALPHA].digest == before


def test_a_copy_under_another_name_and_folder_has_the_same_digest_and_a_changed_answer_another(world):
    original = world / "runs" / "audit1" / f"{ALPHA}.jsonl"
    records = [json.loads(text) for text in original.read_text(encoding="utf-8").splitlines()]
    (world / "runs" / "elsewhere").mkdir()
    (world / "runs" / "elsewhere" / "copy.jsonl").write_bytes(original.read_bytes())
    write_jsonl(world / "runs" / "elsewhere" / "changed.jsonl", [dict(r, a="Rake") if r.get("a") == "Rake." else r for r in records])
    write_jsonl(world / "runs" / "elsewhere" / "other_fields.jsonl", [dict(r, pt=99, prov="hub:Beta", extra="kept") for r in records])
    found = by_route(discover(past(world)))
    assert found["copy"].digest == found["other_fields"].digest == found[ALPHA].digest
    assert found["changed"].digest not in ("", found[ALPHA].digest) and found["fp8_beta-fp8"].digest != found[ALPHA].digest


def test_a_session_that_could_not_be_read_has_no_digest(world):
    path = world / "runs" / "audit1" / f"{ALPHA}.jsonl"
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps({**line("t1-fruit", "Pear", ts=1004.0), "pt": "12"}) + "\n")
    session = by_route(discover(past(world)))[ALPHA]
    assert session.error and session.digest == ""
    assert by_route(discover(past(world)))["fp8_beta-fp8"].digest != ""


# session files: odd lines -----------------------------------------------------------------
GOOD = line("t1-fruit", "Pear", ts=1004.0, first={"Pe": -0.1, "Apple": -2.5})
FLAGGED = {
    "ts as a date": ({**GOOD, "ts": "2026-01-01T00:00:00Z"}, "ts"),
    "ts in milliseconds": ({**GOOD, "ts": 1_800_000_000_000.0}, "ts"),
    "the answer as a number": ({**GOOD, "a": 123}, "a"),
    "prompt tokens as text": ({**GOOD, "pt": "12"}, "pt"),
    "prompt tokens as no number": ('{"ts": 1004.0, "t": "t1", "q": "t1-fruit", "status": 200, "a": "Pear", "pt": NaN}', "pt"),
    "the cost in millisats as text": ({**GOOD, "msat": "40"}, "msat"),
    "the provider as a list": ({**GOOD, "prov": ["hub:Alpha", DECOY_SECRETS[0]]}, "prov"),
    "the model as a table": ({**GOOD, "model": {"name": DECOY_SECRETS[2]}}, "model"),
    "the status as text": ({**GOOD, "status": "200"}, "status"),
    "the question as a number": ({**GOOD, "q": 7}, "q"),
    "probabilities as text": ({**GOOD, "lp": "none"}, "lp"),
}
MINUS_INFINITY = '{"ts": 1004.0, "t": "t1", "q": "t1-fruit", "status": 200, "a": "Pear", "lp": [["Pe", -0.1, [["Pe", -0.1], ["Apple", -Infinity]]]]}'
TOLERATED = {  # the line, then the first-token list its turn holds
    "an entry of null": ({**GOOD, "lp": [None]}, None),
    "an empty entry": ({**GOOD, "lp": [[]]}, None),
    "a null list": ({**GOOD, "lp": [["Pe", -0.1, None]]}, None),
    "a null log-probability": ({**GOOD, "lp": [["Pe", None, [["Pe", None], ["Apple", -2.5]]]]}, {"Apple": -2.5}),
    "a log-probability of minus infinity": (MINUS_INFINITY, {"Pe": -0.1}),
    "listed entries that are not pairs": ({**GOOD, "lp": [["Pe", -0.1, ["Pe", ["Apple"], None, ["Fig", "-1.0"], ["Plum", -2.0]]]]}, {"Plum": -2.0}),
}
PASSED_OVER = {
    "a line with half a character in the middle of the file": b'{"ts": 1, "status": 200, "a": "caf\xc3"}\n',
    "a line nested too deep for the parser": b'{"ts": 1004.0, "status": 200, "a": ' + b"[" * 100_000 + b"]" * 100_000 + b"}\n",
    "a line that is not text": b"\xff\xfe\x00\x01 not a line\n",
}


def add_to(path, added):
    raw = added if isinstance(added, bytes) else ((added if isinstance(added, str) else json.dumps(added)) + "\n").encode("utf-8")
    with path.open("ab") as handle:
        handle.write(raw)
    return path


def add_line(world, added, route=ALPHA):
    return add_to(world / "runs" / "audit1" / f"{route}.jsonl", added)


@pytest.mark.parametrize("name", FLAGGED)
def test_a_field_that_holds_the_wrong_kind_of_value_marks_its_file_and_no_other(world, tmp_path, name):
    added, field = FLAGGED[name]
    add_line(world, added)
    store = Store(tmp_path / "cache" / "oiv.sqlite")
    sessions = by_route(discover(past(world), store))
    odd, other = sessions[ALPHA], sessions["fp8_beta-fp8"]
    assert other.error is None and (other.turns, other.ok) == (1, 1)
    assert odd.error.startswith(f"audit1/{ALPHA}.jsonl, line 5: {field} holds ")
    assert not any(secret in odd.error for secret in DECOY_SECRETS) and "\n" not in odd.error
    assert odd.turns == 5 and (odd.started, odd.ended) == (1000.0, 1004.0 if field != "ts" else 1003.0)
    whole, page = load_turns(odd), read_page(odd, 0, 10)
    assert len(whole) == 5 and [turn for turn, _ in page] == whole and page[4][1] == (
        added if isinstance(added, dict) else json.loads(added))
    assert store.keys("summary") == [str(other.path)]  # a summary with an error is not kept, so the file is read again


def test_a_marked_file_is_read_again_and_clears_once_it_is_mended(world, tmp_path):
    path = world / "runs" / "audit1" / f"{ALPHA}.jsonl"
    mended = path.read_bytes()
    add_line(world, {**GOOD, "pt": "12"})
    store = Store(tmp_path / "cache" / "oiv.sqlite")
    assert by_route(discover(past(world), store))[ALPHA].error
    assert by_route(discover(past(world), store))[ALPHA].error
    path.write_bytes(mended)
    assert by_route(discover(past(world), store))[ALPHA].error is None and len(store.keys("summary")) == 2


def test_more_than_one_odd_line_is_counted_and_the_first_is_named(world):
    for extra in ({**GOOD, "pt": "12"}, GOOD, {**GOOD, "a": 5}, {**GOOD, "prov": []}):
        add_line(world, extra)
    error = by_route(discover(past(world)))[ALPHA].error
    assert error.startswith(f"audit1/{ALPHA}.jsonl, line 5: pt holds text") and "2 more lines" in error


@pytest.mark.parametrize("name", TOLERATED)
def test_token_probabilities_in_an_odd_shape_are_read_as_far_as_they_go(world, name):
    added, first_token = TOLERATED[name]
    add_line(world, added)
    session = by_route(discover(past(world)))[ALPHA]
    whole = load_turns(session)
    assert whole[4].first_token == first_token and whole[4].answer == "Pear" and whole[4].ok
    assert session.error is None and (session.turns, session.ok) == (5, 4)
    assert [turn for turn, _ in read_page(session, 0, 10)] == whole and whole[0].first_token == {"Pe": -0.1, "Apple": -2.5}


@pytest.mark.parametrize("name", PASSED_OVER)
def test_a_line_the_parser_cannot_read_is_passed_over_like_any_line_that_is_no_record(world, name):
    add_line(world, PASSED_OVER[name])
    add_line(world, GOOD)
    session = by_route(discover(past(world)))[ALPHA]
    assert session.error is None and (session.turns, session.ok) == (5, 4)
    whole = load_turns(session)
    assert len(whole) == 5 and whole[4].answer == "Pear" and [turn for turn, _ in read_page(session, 0, 10)] == whole
    assert read_page(session, 4, 1)[0][1]["a"] == "Pear"


def test_a_last_line_cut_in_the_middle_of_a_character_is_passed_over(world):
    add_line(world, b'{"ts": 1, "status": 200, "a": "caf\xc3')  # a session still being written
    session = by_route(discover(past(world)))[ALPHA]
    assert session.error is None and (session.turns, session.ok) == (4, 3)
    assert len(load_turns(session)) == len(read_page(session, 0, 10)) == 4


def test_half_of_a_two_part_character_in_an_answer_is_replaced_and_the_session_is_read(world, tmp_path):
    half = '{"ts": 1004.0, "t": "t1", "q": "t1-fruit", "status": 200, "a": "Pear \\ud83d", "r": "why \\udc00 not", "prov": "hub:Alpha"}'
    add_line(world, half)
    store = Store(tmp_path / "cache" / "oiv.sqlite")
    session = by_route(discover(past(world), store))[ALPHA]
    assert session.error is None and (session.turns, session.ok) == (5, 4)
    turn = load_turns(session)[4]
    assert (turn.answer, turn.reasoning) == ("Pear \ufffd", "why \ufffd not")
    assert read_page(session, 4, 1)[0][0] == turn
    json.dumps(dataclasses.asdict(session), default=str, ensure_ascii=False).encode("utf-8")  # nothing kept is half a character
    assert session.digest == answers_digest([("t1-fruit", "Pear"), ("t1-tool", "Rake."),
                                             ("t3-rivers", " Rivers carry silt to the sea"), ("t1-fruit", "Pear \ufffd")])


def test_a_run_file_that_cannot_be_opened_stays_in_the_list_with_what_went_wrong(world, tmp_path):
    (world / "runs" / "audit1" / "folder.jsonl").mkdir()
    store = Store(tmp_path / "cache" / "oiv.sqlite")
    sessions = by_route(discover(past(world), store))
    odd = sessions["folder"]
    assert odd.error.startswith("audit1/folder.jsonl: ") and str(world) not in odd.error
    assert (odd.turns, odd.ok, odd.digest, odd.started) == (0, 0, "", None)
    assert sessions[ALPHA].error is None and sessions["fp8_beta-fp8"].error is None
    assert str(odd.path) not in store.keys("summary")
    assert load_turns(sessions[ALPHA])[0].answer == "Pear"


# references read from run files -----------------------------------------------------------
HALF = '{"ts": 1004.0, "t": "t1", "q": "t1-fruit", "status": 200, "a": "Pear \\ud83d", "prov": "hub:Alpha"}'


def small_reference(world, **changes):
    """A reference over made-up run files in the small world, with one honest run."""
    run, honest = world / "runs" / "ref" / "maker.jsonl", world / "runs" / "self1" / "maker.jsonl"
    write_jsonl(run, [
        line("t1-fruit", "Pear", ts=1.0, provider="generic:api.maker.example", first={"Pe": -0.1, "Apple": -2.5}),
        line("t3-rivers", " Rivers run", ts=2.0, provider="generic:api.maker.example", pt=30),
        line("t1-fruit", "", status=502, ts=3.0),
        line("t1-fruit", "Apple", ts=4.0, provider="generic:api.maker.example", first={"Pe": -0.2, "Apple": -2.0}),
    ])
    write_jsonl(honest, [line("t1-fruit", "Pear", ts=9.0, provider="generic:api.maker.example")])
    return dataclasses.replace(ReferenceConfig(
        id="model-x.maker", label="Maker's service", kind="maker-api", model="model-x", adapter="probe-runs",
        reference_run=run, honest_runs=[honest], questions=world / "questions.json",
        same_service=["generic:api.maker.example"], seed=7), **changes)


def refused(config) -> str:
    with pytest.raises(ConfigError) as error:
        reference_runs.load(config)
    said = str(error.value)
    assert said.startswith("reference 'model-x.maker': ") and "\n" not in said and not said.endswith(".")
    return said


def test_an_honest_run_that_does_not_exist_is_refused_by_its_path(world):
    config = small_reference(world)
    gone = world / "runs" / "self2" / "maker.jsonl"
    assert f"the honest run {gone} does not exist" in refused(dataclasses.replace(config, honest_runs=[*config.honest_runs, gone]))


def test_a_reference_run_that_does_not_exist_or_is_not_named_is_refused(world):
    gone = world / "runs" / "ref" / "gone.jsonl"
    assert f"the reference run {gone} does not exist" in refused(small_reference(world, reference_run=gone))
    assert "names no reference_run" in refused(small_reference(world, reference_run=None))


def test_a_question_file_a_reference_names_that_does_not_exist_is_refused_by_its_path(world):
    """The question file says which statistics each test is measured by, so one left out in silence would change the readings."""
    gone = world / "nowhere" / "questions.json"
    said = refused(dataclasses.replace(small_reference(world), questions=gone))
    assert f"the question file {gone} does not exist" in said and "fix questions in the config" in said


def test_a_question_file_a_reference_cannot_read_is_refused_by_its_path(world):
    config = small_reference(world)
    (world / "questions.json").write_text('{"tests": ', encoding="utf-8")
    assert f"the question file {world / 'questions.json'} could not be read" in refused(config)


@pytest.mark.parametrize("which", ["the reference run", "an honest run"])
def test_an_answer_in_a_reference_that_names_no_question_is_refused_by_file_and_line(world, which):
    config = small_reference(world)
    path, number = (config.reference_run, 5) if which == "the reference run" else (config.honest_runs[0], 2)
    add_to(path, {"ts": 10.0, "status": 200, "a": "Pear"})
    assert f"{path}, line {number}: the answer has no q" in refused(config)


@pytest.mark.parametrize("name", FLAGGED)
def test_a_reference_line_with_a_field_of_the_wrong_kind_is_refused_by_file_and_line(world, name):
    added, field = FLAGGED[name]
    config = small_reference(world)
    add_to(config.reference_run, added)
    said = refused(config)
    assert f"{config.reference_run}, line 5: {field} holds " in said and not any(secret in said for secret in DECOY_SECRETS)


@pytest.mark.parametrize("name", TOLERATED)
def test_token_probabilities_in_an_odd_shape_are_read_in_a_reference_as_in_a_session(world, name):
    added, first_token = TOLERATED[name]
    config = small_reference(world)
    add_to(config.reference_run, added)
    answers = reference_runs.load(config).run.answers
    assert len(answers) == 4 and answers[3].first_token == first_token and answers[0].first_token == {"Pe": -0.1, "Apple": -2.5}


@pytest.mark.parametrize("name", PASSED_OVER)
def test_a_reference_line_the_parser_cannot_read_is_passed_over(world, name):
    config = small_reference(world)
    add_to(config.reference_run, PASSED_OVER[name])
    add_to(config.reference_run, GOOD)
    assert [a.text for a in reference_runs.load(config).run.answers] == ["Pear", " Rivers run", "Apple", "Pear"]


def test_a_reference_and_a_session_read_one_file_to_the_same_answers_whatever_it_holds(world):
    config = small_reference(world)
    for added in (*PASSED_OVER.values(), HALF, *(added for added, _ in TOLERATED.values()), {**GOOD, "q": None, "status": 500}):
        add_to(config.reference_run, added)
    reference = reference_runs.load(config)
    session = next(s for s in discover(past(world)) if s.tag == "ref")
    assert session.error is None and session.ok == len(reference.run.answers) == 10
    assert session.digest == reference.run.digest
    assert [(t.question, t.answer, t.prompt_tokens, t.first_token) for t in load_turns(session) if t.ok] == [
        (a.question, a.text, a.prompt_tokens, a.first_token) for a in reference.run.answers]
    assert reference.source["answers"] == 10 and reference.source["first"] == 1.0 and reference.source["last"] == 1004.0


# a workspace: one file's trouble stays with that file ---------------------------------------
REFERENCE_ENTRY = """
[[reference]]
id = "model-x.maker"
label = "Maker's service"
kind = "maker-api"
model = "model-x"
adapter = "probe-runs"
reference_run = "{world}/runs/ref/maker.jsonl"
honest_runs = ["{world}/runs/self1/maker.jsonl"]
questions = "{world}/questions.json"
same_service = ["generic:api.maker.example"]
seed = 7
"""
FOLDER_ENTRY = """
[[reference]]
id = "model-x.maker"
model = "model-x"
path = "{world}/kept"
"""


def tiny(world, reference=REFERENCE_ENTRY):
    """The small world with a reference, a rules file and a config. Two of its four sessions
    are scored: the first audit file and the honest run."""
    small_reference(world)
    (world / "rules.toml").write_text(AUDIT_RULES, encoding="utf-8")
    (world / "config.toml").write_text(f"""
[studio]
rules = "{world}/rules.toml"
cache = "{world}/cache"

[[source]]
name = "past"
runs = "{world}/runs"
questions = "{world}/questions.json"
routes = "{world}/routes.json"
proxy_db = "{world}/state/proxy.db"
model = "model-x"
""" + reference.format(world=world), encoding="utf-8")
    return world / "config.toml"


def tiny_with_a_folder(world):
    """The same, with the reference kept as a folder the way a fetched one is."""
    config = tiny(world, FOLDER_ENTRY)
    folder.save(reference_runs.load(small_reference(world)), world / "kept")
    return config


def of(workspace, route, tag="audit1"):
    return next(o for o in workspace.outcomes.values() if (o.session.tag, o.session.route) == (tag, route))


def weighed(workspace, but=ALPHA):
    return {(o.session.tag, o.session.route): (o.role, o.verdict, o.db, [dataclasses.asdict(f) for f in o.firings])
            for o in workspace.outcomes.values() if o.session.route != but}


def stopped(arguments):
    """The command's exit status. Ctrl-C that comes through as an error fails the test here,
    since pytest would take it for its own and end the whole run."""
    try:
        return cli.main(arguments)
    except KeyboardInterrupt:
        pytest.fail("Ctrl-C came out of the command as an error")


def test_a_session_that_cannot_be_read_is_never_replayed_and_weighs_on_no_other(world):
    config = tiny(world)
    add_line(world, {**GOOD, "pt": "12"})
    workspace = Workspace.open(config)
    odd = of(workspace, ALPHA)
    assert (odd.role, odd.reference, odd.verdict.kind, odd.verdict.text) == ("unreadable", None, "unreadable", "This file could not be read")
    assert workspace.pending == [of(workspace, "maker", "self1").session.id]
    workspace.run(workers=0)
    assert (odd.role, odd.replayed, odd.firings, odd.db, odd.verdict.kind) == ("unreadable", False, [], None, "unreadable")
    assert workspace.store.keys("replay") == [of(workspace, "maker", "self1").session.id]
    assert sorted(o.role for o in workspace.outcomes.values()) == ["no-reference", "reference", "scored", "unreadable"]
    with_the_odd_file = weighed(workspace)
    (world / "runs" / "audit1" / f"{ALPHA}.jsonl").unlink()
    assert weighed(Workspace.open(config)) == with_the_odd_file  # the others read as they do with the file taken away


@pytest.mark.parametrize("workers", [0, 2])
def test_a_session_whose_replay_fails_is_marked_and_the_others_finish(world, workers):
    workspace = Workspace.open(tiny(world))
    lost, other = of(workspace, ALPHA), of(workspace, "maker", "self1")
    assert sorted(workspace.pending) == sorted([lost.session.id, other.session.id])
    lost.session.path.unlink()  # the file goes away after it was read and before it is replayed
    seen = []
    workspace.run(workers=workers, progress=lambda done, total: seen.append((done, total)))
    assert (lost.role, lost.replayed, lost.verdict.text) == ("unreadable", False, "This file could not be read")
    assert lost.session.error.startswith(f"audit1/{ALPHA}.jsonl: the replay stopped (") and str(world) not in lost.session.error
    assert other.replayed and other.role == "scored" and other.verdict.kind not in ("pending", "unreadable")
    assert workspace.pending == [] and workspace.progress["state"] == "done" and sorted(seen) == [(1, 2), (2, 2)]
    assert workspace.store.keys("replay") == [other.session.id]


def test_a_reference_that_stops_loading_in_the_middle_of_a_replay_is_blamed_on_no_session(world):
    workspace = Workspace.open(tiny(world))
    add_to(world / "runs" / "ref" / "maker.jsonl", {"ts": 10.0, "status": 200, "a": "Pear"})
    pipeline._BENCH.clear()  # as in a worker that has not loaded the reference yet
    with pytest.raises(ConfigError, match="reference 'model-x.maker': .*, line 5: the answer has no q"):
        workspace.run(workers=0)
    assert all(o.session.error is None and o.role != "unreadable" for o in workspace.outcomes.values())


def test_a_reference_read_from_run_files_that_cannot_be_loaded_is_named_with_its_file(world, capsys):
    config = tiny(world)
    run = world / "runs" / "ref" / "maker.jsonl"
    add_to(run, {"ts": 10.0, "status": 200, "a": "Pear"})
    with pytest.raises(ConfigError, match="reference 'model-x.maker': .*, line 5: the answer has no q") as refused:
        Workspace.open(config)
    assert str(run) in str(refused.value)
    assert cli.main(["replay", "--config", str(config), "--workers", "0"]) == 2
    said = capsys.readouterr().err
    assert said == f"In {config}, reference 'model-x.maker': {run}, line 5: the answer has no q, so nothing says which question it answers.\n"


def test_a_reference_kept_as_a_folder_that_cannot_be_loaded_is_named_with_its_folder(world, capsys):
    config = tiny_with_a_folder(world)
    assert len(Workspace.open(config).references) == 1
    (world / "kept" / "reference.json").write_text('{"format": ', encoding="utf-8")
    with pytest.raises(ConfigError) as refused:
        Workspace.open(config)
    assert str(refused.value).startswith(f"reference 'model-x.maker', kept in {world / 'kept'}: ")
    assert cli.main(["replay", "--config", str(config), "--workers", "0"]) == 2
    said = capsys.readouterr().err
    assert said.count("\n") == 1 and said.startswith(f"In {config}, reference 'model-x.maker', kept in {world / 'kept'}: ")


def test_a_reference_whose_loader_breaks_down_is_still_named_with_its_place(world, monkeypatch):
    config = tiny_with_a_folder(world)

    def broken(path):
        raise KeyError("q")

    monkeypatch.setattr(folder, "load", broken)
    with pytest.raises(ConfigError) as refused:
        Workspace.open(config)
    assert str(refused.value) == f"reference 'model-x.maker' could not be loaded from {world / 'kept'} (KeyError: 'q')"


@pytest.mark.parametrize("command", [["replay", "--workers", "0"], ["validate"]])
def test_a_reference_whose_folder_is_gone_is_named_in_one_line_with_where_it_was_expected(world, capsys, command):
    config = tiny_with_a_folder(world)
    with config.open("a", encoding="utf-8") as handle:
        handle.write(f'\n[[validation]]\nreference = "model-x.maker"\nsource = "past"\ntext_audit = "{world}/none.json"\n')
    shutil.rmtree(world / "kept")
    assert stopped([command[0], "--config", str(config), *command[1:]]) == 2
    printed = capsys.readouterr()
    assert printed.err == (f"In {config}, reference 'model-x.maker': the folder {world / 'kept'} does not exist. "
                           "Fetch it again with oiv fetch, or fix the path in the config.\n") and printed.out == ""


def reference_rows(world) -> list:
    with sqlite3.connect(world / "cache" / "oiv.sqlite") as db:
        return sorted(db.execute("SELECT key, fingerprint, value FROM kept WHERE kind = 'reference'"))


@pytest.mark.parametrize("put_back", ["the same folder", "a folder written anew"])
def test_a_reference_folder_that_is_put_back_is_loaded_again_with_the_cache_left_alone(world, capsys, put_back):
    config = tiny_with_a_folder(world)
    replay = ["replay", "--config", str(config), "--workers", "0"]
    assert cli.main(replay) == 0
    first, rows = capsys.readouterr().out, reference_rows(world)
    (world / "kept").rename(world / "away")
    assert cli.main(replay) == 2 and "does not exist" in capsys.readouterr().err
    assert reference_rows(world) == rows  # the refused run kept nothing about the reference
    if put_back == "the same folder":
        (world / "away").rename(world / "kept")
    else:
        time.sleep(0.01)
        folder.save(folder.load(world / "away"), world / "kept")
    assert cli.main(replay) == 0
    again = capsys.readouterr().out
    strip = lambda printed: [row for row in printed.splitlines() if not row.startswith("Read sessions in")]
    assert strip(again) == strip(first) and "This session is the reference  1" in first


def test_a_reference_whose_run_file_is_gone_is_named_in_one_line(world, capsys):
    config = tiny(world)
    run = world / "runs" / "ref" / "maker.jsonl"
    run.unlink()
    assert cli.main(["replay", "--config", str(config), "--workers", "0"]) == 2
    assert capsys.readouterr().err == (f"In {config}, reference 'model-x.maker': the reference run {run} does not exist. "
                                       "Put the file back, or fix reference_run in the config.\n")


def test_the_replay_command_says_which_files_it_could_not_read_and_why(world, capsys):
    config = tiny(world)
    add_line(world, {**GOOD, "pt": "12"})
    assert cli.main(["replay", "--config", str(config), "--workers", "0"]) == 0
    printed = capsys.readouterr()
    assert "This file could not be read  1" in printed.out
    assert printed.err == f"Not read: audit1/{ALPHA}.jsonl, line 5: pt holds text where a number is meant\n"
    assert cli.main(["replay", "--config", str(config), "--workers", "0", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)["sessions"]
    assert sorted(str(row["error"]) for row in rows) == [
        "None", "None", "None", f"audit1/{ALPHA}.jsonl, line 5: pt holds text where a number is meant"]


# stopping from the keyboard -----------------------------------------------------------------
def test_a_replay_stopped_from_the_keyboard_keeps_what_was_done_and_says_so_in_one_line(world, monkeypatch, capsys):
    config = tiny(world)
    real, calls = pipeline.replay_session, []

    def stopped_at_the_second(*job):
        calls.append(job)
        if len(calls) == 2:
            raise KeyboardInterrupt
        return real(*job)

    monkeypatch.setattr(pipeline, "replay_session", stopped_at_the_second)
    assert stopped(["replay", "--config", str(config), "--workers", "0"]) == 130
    printed = capsys.readouterr()
    assert printed.err == "Stopped. 1 of 2 sessions replayed and kept.\n" and printed.out == ""
    assert len(Store(world / "cache" / "oiv.sqlite").keys("replay")) == 1


def test_ctrl_c_while_the_sessions_are_read_ends_the_command_in_one_line(world, monkeypatch, capsys):
    config = tiny(world)

    def interrupted(*_):
        raise KeyboardInterrupt

    monkeypatch.setattr(pipeline, "discover", interrupted)
    assert stopped(["replay", "--config", str(config)]) == 130
    printed = capsys.readouterr()
    assert printed.err == "Stopped before any session was replayed.\n" and printed.out == ""


def test_ctrl_c_in_validate_ends_the_command_in_one_line(world, monkeypatch, capsys):
    from oiv import validate as validation

    def interrupted(*_):
        raise KeyboardInterrupt

    monkeypatch.setattr(validation, "validate", interrupted)
    assert stopped(["validate", "--config", str(tiny(world))]) == 130
    printed = capsys.readouterr()
    assert printed.err == "Stopped. No table was saved.\n" and printed.out == ""
    assert not (world / "cache" / "validation.txt").exists()


SLOWLY = '''"""For two tests: replays that take a while, so a run is still going when it is stopped. A
worker leaves its process number in a folder when one is named, so a test can end it from outside."""
import os
import time

from oiv import pipeline

_replay = pipeline.replay_session


def replay_session(*job):
    if os.environ.get("WORKER_NUMBERS"):
        open(os.path.join(os.environ["WORKER_NUMBERS"], str(os.getpid())), "w").close()
    time.sleep(1.0)
    return _replay(*job)
'''
DRIVE = '''import sys

import slowly
from oiv import cli, pipeline

if __name__ == "__main__":
    pipeline.replay_session = slowly.replay_session
    sys.exit(cli.main(["replay", "--config", sys.argv[1], "--workers", "4"]))
'''


def kept_replays(cache) -> int:
    if not cache.exists():
        return 0
    try:
        with sqlite3.connect(cache, timeout=5) as db:
            return db.execute("SELECT COUNT(*) FROM kept WHERE kind = 'replay'").fetchone()[0]
    except sqlite3.OperationalError:
        return 0


@pytest.mark.skipif(os.name == "nt", reason="the signal goes to a process group")
def test_ctrl_c_ends_a_replay_and_its_workers_at_once_and_keeps_what_was_done(tmp_path):
    root = build_audit_world(tmp_path / "w")
    (tmp_path / "slowly.py").write_text(SLOWLY, encoding="utf-8")
    (tmp_path / "drive.py").write_text(DRIVE, encoding="utf-8")
    paths = [str(tmp_path), *(p for p in os.environ.get("PYTHONPATH", "").split(os.pathsep) if p)]
    process = subprocess.Popen([sys.executable, str(tmp_path / "drive.py"), str(root / "config.toml")],
                               env=dict(os.environ, PYTHONPATH=os.pathsep.join(paths)), start_new_session=True,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    group, cache = os.getpgid(process.pid), root / "cache" / "oiv.sqlite"
    try:
        limit = time.monotonic() + 90
        while kept_replays(cache) < 2:  # the run is under way and something is kept
            assert process.poll() is None and time.monotonic() < limit, process.communicate()
            time.sleep(0.05)
        os.killpg(group, signal.SIGINT)  # what a terminal does on Ctrl-C: every process of the command gets it
        sent = time.monotonic()
        out, err = process.communicate(timeout=60)
        took = time.monotonic() - sent
        limit = time.monotonic() + 10
        while time.monotonic() < limit:
            try:
                os.killpg(group, 0)
            except ProcessLookupError:
                break  # no process of the command is left
            time.sleep(0.05)
        else:
            pytest.fail("worker processes were still there ten seconds after the command ended")
    finally:
        try:
            os.killpg(group, signal.SIGKILL)
        except ProcessLookupError:
            pass
    said = re.fullmatch(r"Stopped\. (\d+) of 27 sessions replayed and kept\.\n", err)
    assert process.returncode == 130 and said and out == "", (process.returncode, out, err)
    done = int(said.group(1))
    assert 2 <= done < 27 and done <= kept_replays(cache) <= done + 1
    assert took < 5.0  # it did not wait for the sessions still in the queue, which takes six seconds and more


@pytest.mark.skipif(os.name == "nt", reason="a process is ended with a signal")
def test_a_worker_ended_from_outside_ends_the_replay_in_one_line_and_keeps_what_was_done(tmp_path, capsys):
    root = build_audit_world(tmp_path / "w")
    (tmp_path / "slowly.py").write_text(SLOWLY, encoding="utf-8")
    (tmp_path / "drive.py").write_text(DRIVE, encoding="utf-8")
    numbers = tmp_path / "numbers"
    numbers.mkdir()
    paths = [str(tmp_path), *(p for p in os.environ.get("PYTHONPATH", "").split(os.pathsep) if p)]
    process = subprocess.Popen([sys.executable, str(tmp_path / "drive.py"), str(root / "config.toml")],
                               env=dict(os.environ, PYTHONPATH=os.pathsep.join(paths), WORKER_NUMBERS=str(numbers)),
                               start_new_session=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    group, cache = os.getpgid(process.pid), root / "cache" / "oiv.sqlite"
    try:
        limit = time.monotonic() + 90
        while kept_replays(cache) < 2:  # the run is under way and something is kept
            assert process.poll() is None and time.monotonic() < limit, process.communicate()
            time.sleep(0.05)
        os.kill(int(next(numbers.iterdir()).name), signal.SIGKILL)  # what a system does to a process when memory runs out
        out, err = process.communicate(timeout=60)
        limit = time.monotonic() + 10
        while time.monotonic() < limit:
            try:
                os.killpg(group, 0)
            except ProcessLookupError:
                break  # no process of the command is left
            time.sleep(0.05)
        else:
            pytest.fail("worker processes were still there ten seconds after the command ended")
    finally:
        try:
            os.killpg(group, signal.SIGKILL)
        except ProcessLookupError:
            pass
    said = re.fullmatch(re.escape(GONE).replace(r"\{\}", r"(\d+)"), err)
    assert process.returncode == 1 and said and out == "", (process.returncode, out, err)
    done = int(said.group(1))
    assert said.group(2) == "27" and 2 <= done < 27 and kept_replays(cache) == done
    assert cli.main(["replay", "--config", str(root / "config.toml"), "--workers", "0"]) == 0  # the next run carries on from there
    assert f"Replayed {27 - done} sessions" in capsys.readouterr().out and kept_replays(cache) == 27


# a loader that says nothing -----------------------------------------------------------------
@pytest.mark.parametrize("words", ["", " \n "])
def test_a_loader_that_refuses_without_a_word_still_names_the_reference_and_its_place(world, monkeypatch, words):
    config = load_config(tiny_with_a_folder(world))

    def wordless(_):
        raise ValueError(words)

    monkeypatch.setattr(folder, "load", wordless)
    with pytest.raises(ConfigError) as refused:
        load_reference(config.references[0])
    assert "reference 'model-x.maker'" in str(refused.value) and str(world / "kept") in str(refused.value)
    assert "\n" not in str(refused.value)


# the saved validation table -----------------------------------------------------------------
def a_report():
    from oiv import validate as validation

    section = validation.Section("First-token probabilities", [validation.Row("audit1", ALPHA, 0.5, 0.5, False, False)])
    return validation.Report(sections=[section])


@pytest.mark.skipif(os.name == "nt", reason="file modes are a POSIX matter")
def test_the_saved_validation_table_and_a_folder_made_for_it_are_private(world, monkeypatch, capsys):
    from oiv import validate as validation

    monkeypatch.setattr(validation, "validate", lambda config: a_report())
    config, saved = tiny(world), world / "cache" / "validation.txt"
    usual = os.umask(0o022)  # under the usual mask a plain write leaves a file every user can read
    try:
        assert cli.main(["validate", "--config", str(config)]) == 0
    finally:
        os.umask(usual)
    assert saved.read_text(encoding="utf-8") == validation.render(a_report(), every_row=True)
    assert f"Full table saved to {saved}" in capsys.readouterr().out
    assert stat.S_IMODE(os.stat(saved).st_mode) == 0o600 and stat.S_IMODE(os.stat(saved.parent).st_mode) == 0o700


@pytest.mark.skipif(os.name == "nt", reason="file modes are a POSIX matter")
def test_an_older_validation_table_is_made_private_and_a_folder_that_was_there_is_left_alone(world, monkeypatch):
    from oiv import validate as validation

    monkeypatch.setattr(validation, "validate", lambda config: a_report())
    config, saved = tiny(world), world / "cache" / "validation.txt"
    saved.parent.mkdir()
    os.chmod(saved.parent, 0o755)
    saved.write_text("an older and much longer table\n" * 50, encoding="utf-8")
    os.chmod(saved, 0o644)
    assert cli.main(["validate", "--config", str(config)]) == 0
    assert saved.read_text(encoding="utf-8") == validation.render(a_report(), every_row=True)
    assert stat.S_IMODE(os.stat(saved).st_mode) == 0o600 and stat.S_IMODE(os.stat(saved.parent).st_mode) == 0o755


# a scored session with odd lines that can still be read ---------------------------------------
def test_a_scored_session_with_odd_lines_that_can_still_be_read_is_replayed_like_any_other(world, capsys):
    config = tiny(world)
    for added in (*PASSED_OVER.values(), HALF, *(added for added, _ in TOLERATED.values())):
        add_line(world, added)
    workspace = Workspace.open(config)
    workspace.run(workers=0)
    alpha = of(workspace, ALPHA)
    assert alpha.session.error is None and alpha.role == "scored" and alpha.replayed and alpha.verdict.kind != "unreadable"
    assert alpha.session.turns == 4 + 1 + len(TOLERATED) and workspace.pending == []


# a rules file that is refused, as a command reports it --------------------------------------
@pytest.mark.parametrize("rules, said", [
    ('[[rule]]\nname = "x"\nmechanism = "token-count"\nevry = 2\n', "was refused. rule 'x': unknown setting 'evry'"),
    ('[[rule]\nname = "x"\n', "is not valid TOML"),
    ('[[rules]]\nname = "x"\nmechanism = "token-count"\n[results]\nlabel_at = 3\n', "was refused. unknown name 'results' at the top of the file"),
    (None, "could not be read"),
])
def test_a_rules_file_that_is_refused_ends_the_command_in_one_line_that_names_it(world, capsys, rules, said):
    config = tiny(world)
    if rules is None:
        (world / "rules.toml").unlink()
    else:
        (world / "rules.toml").write_text(rules, encoding="utf-8")
    assert cli.main(["replay", "--config", str(config), "--workers", "0"]) == 2
    printed = capsys.readouterr()
    assert printed.err.count("\n") == 1 and printed.err.startswith(f"In {config}, the rules file {world / 'rules.toml'} ")
    assert said in printed.err and printed.out == ""


# the studio with odd files in the folder ----------------------------------------------------
MILLIS = 1_800_000_000_000.0  # a moment written in milliseconds


def start(config, **options):
    return TestClient(create_app(config, background=False, allowed_hosts=["testserver"], **options))


def shown(client, path, status=200):
    response = client.get(path)
    assert response.status_code == status, (path[:80], response.status_code)
    return html.unescape(response.text)


def sid(workspace, tag, route):
    (session,) = [s for s in workspace.sessions if (s.tag, s.route) == (tag, route)]
    return session.id


@pytest.fixture(scope="module")
def odd(tmp_path_factory):
    """The made-up audit with odd files added. Each is a session of its own or sits in a session
    that is not scored, so every scored session holds what it holds in the plain audit."""
    root = build_audit_world(tmp_path_factory.mktemp("odd"))
    runs, began = root / "runs", 1_800_500_000.0

    def lines():
        return [line(a.question, a.text, ts=began + 2.0 * i, provider="hub:Maker", pt=a.prompt_tokens, first=a.first_token,
                     id=f"odd-{i}") for i, a in enumerate(Maker().answers(2, seed=5))]

    bent = lines()
    bent[3]["pt"], bent[5]["prov"], bent[6]["status"] = "12", ["hub:Maker", DECOY_SECRETS[0]], "200"
    write_jsonl(runs / "audit2" / "wl_node_bent.jsonl", bent)
    write_jsonl(runs / "audit2" / "wl_node_millis.jsonl", [dict(r, ts=MILLIS + 2000.0 * i) for i, r in enumerate(lines())])
    (runs / "audit2" / "wl_node_folder.jsonl").mkdir()
    for added in (*PASSED_OVER.values(), HALF, *(added for added, _ in TOLERATED.values())):
        add_to(root / "direct" / "gamma.jsonl", {**added, "model": "vendor/model-y", "prov": "Gamma"} if isinstance(added, dict) else added)
    client = start(root / "config.toml")
    return client, client.app.state.studio.workspace, root


UNREADABLE = {
    "wl_node_bent": "audit2/wl_node_bent.jsonl, line 4: pt holds text where a number is meant (2 more lines with something unexpected)",
    "wl_node_millis": ("audit2/wl_node_millis.jsonl, line 1: ts holds a number no date goes with where seconds since 1970 are meant "
                       "(9 more lines with something unexpected)"),
    "wl_node_folder": "audit2/wl_node_folder.jsonl: ",
}


def test_every_page_answers_with_odd_files_in_the_folder(odd):
    client, workspace, _ = odd
    assert len(workspace.sessions) == 33
    shown(client, "/"), shown(client, "/rules")
    assert "No page with that address" in shown(client, "/no/such/page", 404)
    for session in workspace.sessions:
        shown(client, f"/sessions/{session.id}")
        every = session.source == "direct" or session.route in UNREADABLE
        for index in range(session.turns if every else min(session.turns, 1)):
            shown(client, f"/sessions/{session.id}/turns/{index}"), shown(client, f"/sessions/{session.id}/turns/{index}?part=1")
    gamma = sid(workspace, None, "gamma")
    assert workspace.outcomes[gamma].session.turns == 10
    assert "Pear \ufffd" in shown(client, f"/sessions/{gamma}/turns/3")  # half of a two-part character, replaced on the page too


def test_scored_sessions_read_as_they_do_without_the_odd_files(odd, audit_world):
    _, workspace, _ = odd
    plain = Workspace.open(audit_world / "config.toml")
    plain.run(workers=0)
    read = lambda space: {(o.session.tag, o.session.route): (o.role, o.verdict.text, o.db and round(o.db, 9))
                          for o in space.outcomes.values()}
    ours, theirs = read(workspace), read(plain)
    assert len(theirs) == 30 and {key: ours[key] for key in theirs} == theirs
    assert {key[1]: ours[key][0] for key in set(ours) - set(theirs)} == dict.fromkeys(UNREADABLE, "unreadable")
    assert len([o for o in workspace.outcomes.values() if o.role == "scored" and o.replayed]) == 27 and workspace.pending == []


def test_a_file_that_could_not_be_read_stays_in_the_list_with_what_went_wrong(odd):
    client, workspace, _ = odd
    text = shown(client, "/")
    assert len(re.findall(r'<a class="row"', text)) == 33 and "27 have a reference" in text
    for route, said in UNREADABLE.items():
        row = text[text.index(f'<a class="row" href="/sessions/{sid(workspace, "audit2", route)}"'):]
        row = row[:row.index("</a>")]
        assert 'data-kind="unreadable"' in row and "This file could not be read" in row and said in row, route
    assert DECOY_SECRETS[0] not in text


def test_the_page_of_a_file_that_could_not_be_read_says_so_and_still_shows_its_prompts(odd):
    client, workspace, _ = odd
    bent = sid(workspace, "audit2", "wl_node_bent")
    text = shown(client, f"/sessions/{bent}")
    for expected in ("This file could not be read", UNREADABLE["wl_node_bent"], "was not replayed", "1 to 10 of 10"):
        assert expected in text, expected
    assert 'id="readings-h"' not in text and 'id="reference-h"' not in text and DECOY_SECRETS[0] not in text
    assert "Prompt 4 of 10" in shown(client, f"/sessions/{bent}/turns/3")
    assert DECOY_SECRETS[0] not in shown(client, f"/sessions/{bent}/turns/5")
    millis = shown(client, f"/sessions/{sid(workspace, 'audit2', 'wl_node_millis')}")
    assert UNREADABLE["wl_node_millis"] in millis and "1 to 10 of 10" in millis
    assert "1800000000000" in shown(client, f"/sessions/{sid(workspace, 'audit2', 'wl_node_millis')}/turns/0")
    gone = shown(client, f"/sessions/{sid(workspace, 'audit2', 'wl_node_folder')}")
    assert "This file could not be read" in gone and UNREADABLE["wl_node_folder"] in gone
    assert "Nothing could be read from this session's file, so no prompt is listed." in gone


def test_what_went_wrong_with_a_file_names_no_host_while_presenting(odd):
    client, workspace, _ = odd
    studio = client.app.state.studio
    studio.presenting = True
    try:
        pages = shown(client, "/") + shown(client, f"/sessions/{sid(workspace, 'audit2', 'wl_node_bent')}")
    finally:
        studio.presenting = False
    assert "wl_node_bent" not in pages and "line 4: pt holds text where a number is meant" in pages


def test_a_page_number_or_a_prompt_index_of_thousands_of_digits_is_no_page(odd):
    client, workspace, _ = odd
    some, digits = workspace.sessions[0].id, "9" * 5000
    for path in (f"/sessions/{some}?page={digits}", f"/sessions/{some}/turns/{digits}", f"/sessions/{some}/turns/{digits}?part=1"):
        assert "with that address" in shown(client, path, 404)


def test_a_request_sees_one_workspace_from_start_to_end(odd, monkeypatch):
    client, workspace, _ = odd
    studio, reads = client.app.state.studio, []

    def taken_once(self):
        reads.append(1)  # the thread that reads the files again swaps the workspace right after a request first looks
        return workspace if len(reads) == 1 else None

    monkeypatch.setattr(type(studio), "workspace", property(taken_once, lambda self, value: None), raising=False)
    some = sid(workspace, "audit1", "wl_node_same0")
    for path in ("/", f"/sessions/{some}", f"/sessions/{some}/turns/0", f"/sessions/{some}/turns/0?part=1", "/rules", "/no/such/page"):
        reads.clear()
        response = client.get(path)
        assert response.status_code == (404 if "such" in path else 200) and "Reading sessions" not in response.text, path
        assert len(reads) == 1, path


# the studio: what a page says when the files could not be read ------------------------------
def notice(client, path="/"):
    text = shown(client, path)
    assert "The studio could not start" in text and client.get("/progress").json()["state"] == "failed"
    return text


def test_a_config_that_cannot_be_read_is_blamed_on_the_config(world):
    config = tiny(world)
    good = config.read_text(encoding="utf-8")
    config.write_text(good + "\n[studio\n", encoding="utf-8")
    client = start(config)
    text = notice(client)
    assert "The config file could not be read" in text and "not valid TOML" in text and "rules file" not in text
    config.write_text(good, encoding="utf-8")
    assert "The studio could not start" not in shown(client, "/")


def test_a_rules_file_that_is_refused_is_blamed_on_the_rules_file(world):
    config = tiny(world)
    (world / "rules.toml").write_text('[[rule]]\nname = "x"\nmechanism = "token-count"\nevry = 2\n', encoding="utf-8")
    client = start(config)
    text = notice(client)
    assert "The rules file could not be read" in text and f"the rules file {world / 'rules.toml'} was refused" in text
    assert "unknown setting 'evry'" in text and "config file could not" not in text
    (world / "rules.toml").write_text(AUDIT_RULES, encoding="utf-8")
    assert "The studio could not start" not in shown(client, "/")


def test_a_routes_file_that_cannot_be_read_is_blamed_on_the_source_and_named(world):
    config = tiny(world)
    good = (world / "routes.json").read_text(encoding="utf-8")
    (world / "routes.json").write_text('{"cut": ', encoding="utf-8")
    client = start(config)
    text = notice(client)
    assert "A file that a source in the config names could not be read" in text
    assert f"source 'past': the routes file {world / 'routes.json'} could not be read" in text
    assert "config file could not" not in text and "rules file" not in text
    (world / "routes.json").write_text(good, encoding="utf-8")
    assert "The studio could not start" not in shown(client, "/")


def test_a_reference_that_cannot_be_loaded_is_blamed_on_the_reference_and_named(world):
    config = tiny(world)
    run = world / "runs" / "ref" / "maker.jsonl"
    good = run.read_bytes()
    add_to(run, {"ts": 10.0, "status": 200, "a": "Pear"})
    client = start(config)
    text = notice(client)
    assert "A reference could not be loaded" in text and f"reference 'model-x.maker': {run}, line 5: the answer has no q" in text
    assert "config file could not" not in text and "rules file" not in text
    run.write_bytes(good)
    assert "The studio could not start" not in shown(client, "/")


def test_a_cache_in_use_by_another_copy_is_blamed_on_the_cache(world, monkeypatch):
    config = tiny(world)
    busy = held_cache(world / "cache" / "oiv.sqlite", monkeypatch)
    try:
        text = notice(start(config))
    finally:
        busy.close()
    assert "The cache could not be used" in text and "Another copy of the program is using the cache" in text
    assert "config file could not" not in text and "rules file" not in text


def test_a_failure_that_names_no_file_blames_no_file(world, monkeypatch):
    config = tiny(world)

    def broken(*_):
        raise RuntimeError("boom")

    monkeypatch.setattr(pipeline, "discover", broken)
    text = notice(start(config))
    assert "RuntimeError: boom" in text and "config file could not" not in text and "rules file" not in text


def test_a_replay_that_stops_is_not_blamed_on_the_config(world, monkeypatch):
    config = tiny(world)

    def broken(*_, **__):
        raise RuntimeError("boom")

    monkeypatch.setattr(Workspace, "run", broken)
    text = notice(start(config))
    assert "replaying them stopped" in text and "RuntimeError: boom" in text
    assert "config file could not" not in text and "rules file" not in text


# the studio: files that change while it runs ------------------------------------------------
def test_a_studio_started_without_its_reference_folder_says_so_and_recovers_when_it_is_back(world):
    config = tiny_with_a_folder(world)
    (world / "kept").rename(world / "away")
    client = start(config)
    text = notice(client)
    assert "A reference could not be loaded" in text and "Fetch it again with oiv fetch, or fix the path in the config" in text
    assert f"reference 'model-x.maker': the folder {world / 'kept'} does not exist" in text
    (world / "away").rename(world / "kept")
    text = shown(client, "/")
    assert "The studio could not start" not in text and len(re.findall(r'<a class="row"', text)) == 4


@pytest.mark.parametrize("what", ["its reference folder goes away", "its config is cut", "its rules file is refused"])
def test_a_running_studio_keeps_its_last_good_read_and_says_what_could_not_be_read_again(world, what):
    config = tiny_with_a_folder(world)
    client = start(config)
    alpha = sid(client.app.state.studio.workspace, "audit1", ALPHA)
    assert "could not be read again" not in shown(client, "/")
    if what == "its reference folder goes away":
        (world / "kept").rename(world / "away")
        mend, said = (lambda: (world / "away").rename(world / "kept")), f"Reference 'model-x.maker': the folder {world / 'kept'} does not exist"
    elif what == "its config is cut":
        good = config.read_text(encoding="utf-8")
        config.write_text(good + "\n[studio\n", encoding="utf-8")
        mend, said = (lambda: config.write_text(good, encoding="utf-8")), "not valid TOML"
    else:
        (world / "rules.toml").write_text('[[rule]]\nname = "x"\nmechanism = "nope"\n', encoding="utf-8")
        mend, said = (lambda: (world / "rules.toml").write_text(AUDIT_RULES, encoding="utf-8")), "unknown mechanism 'nope'"
    for path in ("/", f"/sessions/{alpha}", f"/sessions/{alpha}/turns/0", "/rules"):
        text = shown(client, path)
        assert "could not be read again" in text and said in text and "what was read before" in text, path
        assert "The studio could not start" not in text
        assert re.search(r'<p class="banner" role="status">[^<]+[^.<][.]</p>', text), path  # whole sentences, with one period at the end
    assert len(re.findall(r'<a class="row"', shown(client, "/"))) == 4 and client.get("/progress").json()["state"] == "ready"
    mend()
    text = shown(client, "/")
    assert "could not be read again" not in text and len(re.findall(r'<a class="row"', text)) == 4


@pytest.mark.parametrize("what", ["its config is cut", "its rules file is refused"])
def test_what_could_not_be_read_again_is_said_in_sentences_that_start_with_a_capital(world, what):
    from oiv.studio.app import FAILED
    config = tiny(world)
    client = start(config)
    shown(client, "/")
    if what == "its config is cut":
        config.write_text(config.read_text(encoding="utf-8") + "\n[studio\n", encoding="utf-8")
        happened = FAILED["config"][0]
    else:
        (world / "rules.toml").write_text('[[rule]]\nname = "x"\nmechanism = "nope"\n', encoding="utf-8")
        happened = FAILED["rules"][0]
    banner = re.search(r'<p class="banner" role="status">([^<]+)</p>', client.get("/").text)[1]
    assert f"{happened} " in banner
    assert banner.split(f"{happened} ", 1)[1][:1].isupper(), banner


def test_what_could_not_be_read_again_names_no_host_while_presenting(world):
    client = start(tiny(world))
    add_to(world / "runs" / "ref" / "maker.jsonl", {"ts": 10.0, "status": 200, "a": "Pear"})
    plain = shown(client, "/")
    assert "could not be read again" in plain and "maker.jsonl, line 5: the answer has no q" in plain
    client.app.state.studio.presenting = True
    hidden = shown(client, "/")
    assert "could not be read again" in hidden and "line 5: the answer has no q" in hidden and "maker" not in hidden


def test_a_reference_folder_that_changes_under_a_running_studio_is_read_again(world):
    config = tiny_with_a_folder(world)
    client = start(config)
    self1 = sid(client.app.state.studio.workspace, "self1", "maker")
    assert "Maker's service" in shown(client, f"/sessions/{self1}")
    reference = folder.load(world / "kept")
    reference.label = "A newer copy of the service"
    time.sleep(0.01)
    folder.save(reference, world / "kept")  # what a fetch does: the folder's files are written anew
    assert "A newer copy of the service" in shown(client, f"/sessions/{self1}")


def test_a_marked_file_that_is_mended_reads_again_on_the_next_page(world):
    config = tiny(world)
    path = world / "runs" / "audit1" / f"{ALPHA}.jsonl"
    mended = path.read_bytes()
    add_line(world, {**GOOD, "pt": "12"})
    client = start(config)
    assert "This file could not be read" in shown(client, "/")
    path.write_bytes(mended)
    assert "This file could not be read" not in shown(client, "/")


# the studio: a notice in place of a part, a proxy that cannot be read, and no telemetry ------
def test_a_part_of_a_page_asked_for_while_a_notice_is_held_is_answered_with_503(world):
    config = tiny(world)
    app = create_app(config, background=None, allowed_hosts=["testserver"])  # nothing is read yet
    client = TestClient(app)
    for state in ("reading", "failed"):
        part = client.get("/sessions/any/turns/0?part=1")
        assert part.status_code == 503 and "<h1" not in part.text and "<nav" not in part.text, state
        assert client.get("/sessions/any/turns/0").status_code == 200 and client.get("/progress").json()["state"] == state
        (world / "rules.toml").write_text('[[rule]]\nname = "x"\nmechanism = "nope"\n', encoding="utf-8")
        app.state.studio.load(workers=0)


def test_a_proxy_database_that_is_no_database_leaves_the_prompt_page_standing(world):
    config = tiny(world)
    (world / "state" / "proxy.db").write_bytes(b"this is a line of text and not a database\n" * 40)
    client = start(config)
    alpha = sid(client.app.state.studio.workspace, "audit1", ALPHA)
    for path in (f"/sessions/{alpha}/turns/0", f"/sessions/{alpha}/turns/0?part=1"):
        text = shown(client, path)
        assert "The proxy's database could not be read" in text and "Every saved field" in text and "Pear" in text
        assert "This source names no proxy database" not in text and "holds no record for this response" not in text
    (world / "state" / "proxy.db").unlink()
    make_proxy_db(world / "state" / "proxy.db")
    text = shown(client, f"/sessions/{alpha}/turns/0")  # the next page tries the database again
    assert "bad gateway" in text and "could not be read" not in text


def test_a_proxy_database_its_daemon_holds_leaves_the_prompt_page_standing(world, monkeypatch):
    monkeypatch.setattr(proxy_db, "WAIT", 0.1, raising=False)
    client = start(tiny(world))
    alpha = sid(client.app.state.studio.workspace, "audit1", ALPHA)
    for opened_before in (False, True):
        busy = sqlite3.connect(world / "state" / "proxy.db", isolation_level=None)
        busy.execute("BEGIN EXCLUSIVE")
        try:
            text = shown(client, f"/sessions/{alpha}/turns/0")
        finally:
            busy.rollback()
            busy.close()
        assert "The proxy's database could not be read" in text and "Pear" in text, opened_before
        assert "bad gateway" in shown(client, f"/sessions/{alpha}/turns/0")


def test_the_studio_sends_no_telemetry_even_when_the_environment_asks_for_it(world, monkeypatch):
    monkeypatch.setenv("FASTAPI_OTEL_AUTO_CONFIGURE", "true")
    app = create_app(tiny(world), background=None, allowed_hosts=["testserver"])
    if "telemetry" not in inspect.signature(FastAPI.__init__).parameters:
        pytest.skip("this FastAPI has no telemetry of its own")
    switches = ("tracing", "metrics", "logs", "auto_configure")  # a FastAPI that keeps these elsewhere fails here, so someone looks
    assert {name: app._telemetry[name] for name in switches} == dict.fromkeys(switches, False)
    assert not app._native_telemetry.enabled()
