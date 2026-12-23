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
    """Answers like one model deployment. `tilt` shifts every distribution toward its last option."""

    def __init__(self, tilt: float = 0.0, prompt_tokens: int = 12):
        self.weights = [0.55 - tilt, 0.25, 0.15, 0.05 + tilt]
        self.tilt = tilt
        self.prompt_tokens = prompt_tokens

    def answer(self, question: str, rng: random.Random) -> str:
        if question.startswith("t1-"):
            return rng.choices(WORDS[question], self.weights)[0]
        if question.startswith("t3-"):
            return " " + rng.choices(OPENINGS[question], self.weights)[0] + rng.choices(TAILS, self.weights)[0]
        digits = "0123456789" if self.tilt == 0 else "0000000123"
        return "".join(rng.choice(digits) for _ in range(rng.randint(20, 30)))

    def first_token(self, question: str, rng: random.Random) -> dict[str, float]:
        options = WORDS.get(question) or OPENINGS.get(question) or ["0", "1", "2", "3"]
        jitter = lambda: rng.uniform(-0.004, 0.004)
        return {o.split()[0]: math.log(w) + jitter() for o, w in zip(options, self.weights)}

    def answers(self, per_question: int, seed: int, order_seed: int | None = None) -> list[Answer]:
        rng = random.Random(seed)
        asked = [q for q in QUESTIONS for _ in range(per_question)]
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
