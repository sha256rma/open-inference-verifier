"""Made-up answer sources for tests. A source is a seeded sampler, so two samples from
the same source differ by chance only and samples from different sources differ by design."""
from __future__ import annotations

import math
import random
from pathlib import Path

from oiv.references.model import Answer, Reference, Run
from oiv.sessions.probe_runs import Turn

TESTS = {
    "t1": {"temperature": 1.0, "max_tokens": 16, "statistics": ["one-word"]},
    "t3": {"temperature": 1.0, "max_tokens": 20, "statistics": ["hamming-50", "first-word"]},
    "t4": {"temperature": 1.0, "max_tokens": 88, "statistics": ["hamming-full"]},
}
QUESTIONS = ["t1-fruit", "t1-tool", "t3-rivers", "t3-winter", "t4-digits"]
WORDS = {"t1-fruit": ["Pear", "Apple", "Fig", "Plum"], "t1-tool": ["Rake", "Saw", "Mallet", "Hammer"]}
OPENINGS = {"t3-rivers": ["The river", "A river", "Rivers often", "This river"],
            "t3-winter": ["In winter", "By winter", "Each winter", "Come winter"]}
TAILS = [" bends east past the mill", " runs cold under ice", " floods the low fields", " feeds the old canal"]


class Maker:
    """Answers like one model deployment. `tilt` shifts every distribution toward its last option. `taste` is the model it
    is on the wider questions further down, which only a call that names them asks."""

    def __init__(self, tilt: float = 0.0, prompt_tokens: int = 12, taste: int = 1):
        self.weights = [0.55 - tilt, 0.25, 0.15, 0.05 + tilt]
        self.tilt = tilt
        self.prompt_tokens = prompt_tokens
        self.taste = taste

    def answer(self, question: str, rng: random.Random) -> str:
        if question in _WIDE:
            options, shares = Source(self.taste).liked(question)
            return rng.choices(options, shares)[0]
        if question.startswith("t1-"):
            return rng.choices(WORDS[question], self.weights)[0]
        if question.startswith("t3-"):
            return " " + rng.choices(OPENINGS[question], self.weights)[0] + rng.choices(TAILS, self.weights)[0]
        digits = "0123456789" if self.tilt == 0 else "0000000123"
        return "".join(rng.choice(digits) for _ in range(rng.randint(20, 30)))

    def first_token(self, question: str, rng: random.Random) -> dict[str, float]:
        jitter = lambda: rng.uniform(-0.004, 0.004)
        if question in _WIDE:
            options, shares = Source(self.taste).liked(question)
            return {o.split()[0]: math.log(w) + jitter() for o, w in zip(options, shares)}
        options = WORDS.get(question) or OPENINGS.get(question) or ["0", "1", "2", "3"]
        return {o.split()[0]: math.log(w) + jitter() for o, w in zip(options, self.weights)}

    def answers(self, per_question: int, seed: int, order_seed: int | None = None, questions: list[str] | None = None) -> list[Answer]:
        """So many answers to each question, in a shuffled order.

        The order and the answers come from one seed unless `order_seed` is given, so the answers to one question are no
        independent draws, and a sample can miss a thing the model says one time in ten altogether. A host that draws its
        answers on its own can look unusual against such a sample. A test that needs a host to match for sure reads against
        `wide_reference`, whose answers are independent.
        """
        rng = random.Random(seed)
        asked = [q for q in questions or QUESTIONS for _ in range(per_question)]
        random.Random(seed if order_seed is None else order_seed).shuffle(asked)
        return [Answer(q, self.answer(q, rng), self.prompt_tokens, self.first_token(q, rng)) for q in asked]


def make_reference(per_question: int = 40, honest: int = 3, honest_per_question: int = 8, seed: int = 11) -> Reference:
    maker = Maker()
    runs = [Run(f"self{i + 1}/maker", maker.answers(honest_per_question, seed=100 + i), Path(f"/data/self{i + 1}/maker.jsonl"))
            for i in range(honest)]
    return Reference(
        id="model-x.maker", label="Maker's service", kind="maker-api", model="model-x", tests=TESTS,
        run=Run("ref/maker", maker.answers(per_question, seed=seed), Path("/data/ref/maker.jsonl")),
        honest=runs, same_service=["generic:api.maker.example"], seed=seed, reasoning=False,
        source={"answers": per_question * len(QUESTIONS), "host": "generic:api.maker.example"},
    )


def texts(answers: list[Answer]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for a in answers:
        out.setdefault(a.question, []).append(a.text)
    return out


def turns(answers: list[Answer], provider: str = "hub:Alpha", failed_at: tuple[int, ...] = ()) -> list[Turn]:
    out = []
    for i, a in enumerate(answers):
        test = a.question.split("-")[0]
        if i in failed_at:
            out.append(Turn(index=i, ts=float(i), test=test, question=a.question, prompt="p", settings={}, status=502, ok=False, error="bad gateway"))
            continue
        out.append(Turn(index=i, ts=float(i), test=test, question=a.question, prompt="p " * 5, settings={}, status=200, ok=True,
                        answer=a.text, prompt_tokens=a.prompt_tokens, completion_tokens=4, provider=provider,
                        first_token=a.first_token, logprob_tokens=1 if a.first_token else 0))
    return out

# A wider made-up world, for what reads many questions ------------------------------------------
WIDE = [f"t1-w{n:02d}" for n in range(30)] + [f"t3-s{n:02d}" for n in range(20)]
_WIDE = frozenset(WIDE)
EVERY = [*QUESTIONS, *WIDE]  # the five questions most tests ask, and the wider ones after them
_WORDS = ("Lamp", "Rope", "Bell", "Kettle", "Basket", "Ladder", "Bucket", "Candle", "Blanket", "Hammer", "Whistle", "Saddle")
_STARTS = ("The old mill", "A grey heron", "Our last boat", "Each small lamp", "That long road", "One green door")
_ENDS = (" stood by the water all year", " went north before the frost", " was sold at the spring fair", " kept its place by the wall")


class Source:
    """A made-up model with a liking of its own for every question. Another `taste` is another model, which says other
    things to most questions. Two samples of one source differ by chance only."""

    def __init__(self, taste: int = 1, prompt_tokens: int = 12):
        self.taste, self.prompt_tokens = taste, prompt_tokens

    def liked(self, question: str) -> tuple[list[str], list[float]]:
        """The few things this model says to a question, and how often it says each of them."""
        draw = random.Random(f"{self.taste} {question}")
        if question.startswith("t1-"):
            return draw.sample(_WORDS, 4), [0.6, 0.25, 0.1, 0.05]
        return [" " + start + end for start in draw.sample(_STARTS, 2) for end in draw.sample(_ENDS, 2)], [0.5, 0.25, 0.15, 0.1]

    def answers(self, each: int, seed: int, questions=WIDE) -> list[Answer]:
        """So many answers to each question, one to each in turn."""
        draw, out = random.Random(seed), []
        for _ in range(each):
            for question in questions:
                options, shares = self.liked(question)
                first = {option.split()[0]: math.log(share) + draw.uniform(-0.004, 0.004) for option, share in zip(options, shares)}
                out.append(Answer(question, draw.choices(options, shares)[0], self.prompt_tokens, first))
        return out


def wide_reference(each: int = 60, taste: int = 1, honest: int | list = 0, honest_each: int = 8, seed: int = 11, **more) -> Reference:
    """A reference over the wider world. `honest` is how many further samples of the same source it holds as honest runs,
    or the runs themselves."""
    source = Source(taste)
    runs = honest if isinstance(honest, list) else [
        Run(f"self{i + 1}/maker", source.answers(honest_each, seed=100 + i), Path(f"/data/self{i + 1}/maker.jsonl")) for i in range(honest)]
    return Reference(id="model-x.maker", label="Maker's service", kind="maker-api", model="model-x", tests=TESTS,
                     run=Run("ref/maker", source.answers(each, seed=seed), Path("/data/ref/maker.jsonl")),
                     **{"honest": runs, "same_service": ["generic:api.maker.example"], "seed": seed, "reasoning": False,
                        "source": {"answers": each * len(WIDE), "host": "generic:api.maker.example"}, **more})
