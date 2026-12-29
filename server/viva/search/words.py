"""Search by words: BM25, written out by hand.

A passage scores high when it contains the words of the question, and more so when those words are rare in
the project. Finding "lease" says a lot, finding "const" says nothing.
"""

import math
import re
from collections import Counter
from collections.abc import Sequence

import numpy as np

from viva.sources.passages import Passage

_WORD = re.compile(r"[A-Za-z][A-Za-z0-9]*|\d+")
_HUMP = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+")

# Words that are in every question. BM25 would give them little weight anyway, this keeps the index smaller
_COMMON = set(
    "a an and are as at be by can do does for from has have how if in is it its not of on or so that the "
    "then there they this to was what when where which who why will with you your".split()
)


def _stem(word: str) -> str:
    """Cuts common endings, so that "retries", "retry" and "retrying" are the same word."""
    for ending, replacement in (("ies", "y"), ("ied", "y"), ("ing", ""), ("ed", ""), ("es", ""), ("s", "")):
        if word.endswith(ending) and len(word) - len(ending) >= 3 and not word.endswith("ss"):
            word = word[: -len(ending)] + replacement
            break
    return word[:-1] if len(word) > 4 and word.endswith("e") else word


def words(text: str) -> list[str]:
    """`refreshToken` counts as "refreshtoken", "refresh" and "token"."""
    found = []
    for whole in _WORD.findall(text):
        parts = _HUMP.findall(whole)
        found += [whole, *parts] if len(parts) > 1 else [whole]
    return [_stem(word) for word in map(str.lower, found) if word not in _COMMON and len(word) > 1]


class WordIndex:
    def __init__(self, passages: Sequence[Passage], k1: float = 1.2, b: float = 0.75):
        # A word in the path or the title says more than one somewhere in the text, so those count three times
        counts = [Counter(words(f"{p.about} {p.text}") + 3 * words(f"{p.path} {p.title}")) for p in passages]
        lengths = np.array([sum(c.values()) for c in counts], dtype=float)
        average = lengths.mean() if len(lengths) else 1.0
        self.size = len(passages)

        places: dict[str, list[tuple[int, int]]] = {}
        for i, count in enumerate(counts):
            for word, times in count.items():
                places.setdefault(word, []).append((i, times))

        # Everything that doesn't depend on the question is worked out once
        self._weights: dict[str, tuple[np.ndarray, np.ndarray]] = {}
        for word, found in places.items():
            where = np.array([i for i, _ in found])
            times = np.array([n for _, n in found], dtype=float)
            rare = math.log(1 + (self.size - len(found) + 0.5) / (len(found) + 0.5))
            # The tenth time a word appears adds almost nothing, and long passages don't win by being long
            often = times * (k1 + 1) / (times + k1 * (1 - b + b * lengths[where] / average))
            self._weights[word] = (where, rare * often)

    def search(self, question: str, count: int = 10) -> list[tuple[int, float]]:
        """The best passages as (position, score), best first."""
        scores = np.zeros(self.size)
        for word in set(words(question)):
            if word in self._weights:
                where, weight = self._weights[word]
                scores[where] += weight
        best = np.argsort(-scores, kind="stable")[:count]
        return [(int(i), float(scores[i])) for i in best if scores[i] > 0]
