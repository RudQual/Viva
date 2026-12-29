"""Puts several result lists into one."""

from collections.abc import Sequence

# Words and meaning. Chosen with half of the questions in evals/search, and checked with the other half
WEIGHTS = (0.2, 1.0)


def combine(*lists: Sequence[int], count: int = 10, k: int = 60, weights: Sequence[float] = ()) -> list[int]:
    """Reciprocal rank fusion.

    The scores of two kinds of search can't be compared: BM25 may say 14.2 where vectors say 0.71. Places
    can. A passage gets 1 / (k + place) from every list it's in, so being quite high in both lists beats
    being first in only one. A list with a small weight has less to say.
    """
    points: dict[int, float] = {}
    for weight, results in zip(weights or [1.0] * len(lists), lists, strict=True):
        for place, item in enumerate(results, start=1):
            points[item] = points.get(item, 0.0) + weight / (k + place)
    return sorted(points, key=lambda item: (-points[item], item))[:count]
