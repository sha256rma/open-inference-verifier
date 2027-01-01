"""The verification mechanisms for the samples of a coding session, as the Authenticate page lists them.

None of them runs yet. The list says what each one does, which samples it reads and who can do it:
this computer, the key a person already has, or an expert with a GPU. spec/samples.md names the
sources behind them.
"""
from __future__ import annotations

from dataclasses import dataclass

from oiv.samples import AFTER_EDIT, AFTER_ERROR, CODE, LONG, SHORT, THINKING, TOOL

HERE, KEY, EXPERT = "here", "key", "expert"
ACTS = (TOOL, AFTER_EDIT, AFTER_ERROR)  # samples of what the model chose to do
WRITES = (CODE, LONG, SHORT, THINKING)  # samples of what the model wrote
ALL = ACTS + WRITES
# Who can run a mechanism: the heading of its group, and a few words beside it.
GROUPS = ((HERE, "On this computer", "Free"), (KEY, "With your key", "Asks the model’s maker"), (EXPERT, "Needs an expert", "Takes a GPU"))


@dataclass(frozen=True)
class Mechanism:
    id: str
    name: str
    what: str
    where: str
    reads: tuple[str, ...]  # the kinds of samples it can read


CATALOG = (
    Mechanism("tool-habits", "Tool habits", "Compares its tools and inputs with the real model’s.", HERE, ACTS),
    Mechanism("writing-habits", "Writing habits", "Compares names, comments and wording.", HERE, WRITES),
    Mechanism("broken-calls", "Broken calls", "Counts tool calls with wrong inputs.", HERE, ACTS),
    Mechanism("token-recount", "Token recount", "Counts the tokens again and compares the bill.", HERE, ALL),
    Mechanism("ask-again", "Ask again", "Asks the maker for the same thing and compares.", KEY, ALL),
    Mechanism("same-tool", "Same tool", "Asks which tool the maker’s model would pick.", KEY, ACTS),
    Mechanism("word-by-word", "Word by word", "Asks the maker how likely each word was.", KEY, WRITES),
    Mechanism("prompt-count", "Prompt count", "Finds a hidden prompt by the maker’s count.", KEY, ALL),
    Mechanism("gpu-replay", "GPU replay", "Runs the real weights and scores every word.", EXPERT, ALL),
    Mechanism("line-up", "Line-up", "Runs cheaper copies too and compares them.", EXPERT, ALL),
    Mechanism("second-opinion", "Second opinion", "Another expert repeats it on another machine.", EXPERT, ALL),
    Mechanism("proof", "Proof", "Proves that a score came from the real weights.", EXPERT, ALL),
)
