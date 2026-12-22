"""The statistics behind the text audit, written from their published definitions.

- One-word answers are compared with the Jensen-Shannon divergence of their distributions.
- Longer answers are compared with the maximum mean discrepancy under a Hamming kernel,
  which counts the positions where two strings hold the same character.
"""
from __future__ import annotations

import unicodedata
from collections import Counter
from typing import Sequence

import numpy as np

PAD = 0


def _without_edge_marks(word: str) -> str:
    """Drops punctuation and symbols (Unicode categories P and S) from both ends of a word."""
    start, end = 0, len(word)
    while start < end and unicodedata.category(word[start])[0] in "PS":
        start += 1
    while end > start and unicodedata.category(word[end - 1])[0] in "PS":
        end -= 1
    return word[start:end]


def one_word(text: str) -> str:
    """The first word of an answer, without case and without punctuation at its edges.

    Invisible format characters are kept, since they are part of what the host sent.
    """
    words = text.split()
    if not words:
        return ""
    return (_without_edge_marks(words[0]) or words[0]).casefold()


def first_word(text: str) -> str:
    """The first word of a longer answer, lowercased and cut at 24 characters."""
    words = text.strip().split()
    return words[0].lower()[:24] if words else ""


def jsd_bits(a: Sequence[str], b: Sequence[str]) -> float:
    """Jensen-Shannon divergence in bits between the answer distributions of two samples."""
    ca, cb = Counter(a), Counter(b)
    keys = list(set(ca) | set(cb))
    p = np.array([ca[k] for k in keys], dtype=float) / max(1, len(a))
    q = np.array([cb[k] for k in keys], dtype=float) / max(1, len(b))
    m = (p + q) / 2
    with np.errstate(divide="ignore", invalid="ignore"):
        left = np.where(p > 0, p * np.log2(p / m), 0.0).sum()
        right = np.where(q > 0, q * np.log2(q / m), 0.0).sum()
    return float((left + right) / 2)


def codepoints(texts: Sequence[str], width: int) -> np.ndarray:
    """One row per text holding its first `width` characters as numbers, padded with PAD."""
    out = np.full((len(texts), width), PAD, dtype=np.int32)
    for i, text in enumerate(texts):
        cut = text[:width]
        if cut:
            out[i, :len(cut)] = np.frombuffer(cut.encode("utf-32-le"), dtype=np.int32)
    return out


def hamming_mmd(ref: Sequence[str], cand: Sequence[str], length: int) -> float:
    """Unbiased squared MMD between two samples of strings under the Hamming kernel.

    Strings count over their first `length` characters. Shorter strings are padded, and
    padding matches padding, so two short strings agree on the positions both lack.
    """
    texts = list(ref) + list(cand)
    width = max(1, max(min(len(s), length) for s in texts))
    x = codepoints(texts, width)
    same = (x[:, None, :] == x[None, :, :]).sum(-1) / length
    nr, nc = len(ref), len(cand)
    krr, kcc, krc = same[:nr, :nr], same[nr:, nr:], same[:nr, nr:]
    return float(
        (krr.sum() - np.trace(krr)) / (nr * (nr - 1))
        - 2 * krc.mean()
        + (kcc.sum() - np.trace(kcc)) / (nc * (nc - 1))
    )
