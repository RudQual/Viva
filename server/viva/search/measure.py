"""How good is the search? Asks questions where the right passage is known."""

import json
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from viva.sources.files import read_folder
from viva.sources.passages import Passage, make_passages

from .words import WordIndex

Search = Callable[[str, int], list[int]]


@dataclass(frozen=True)
class Scores:
    found_1: float  # how often the right passage is the first one
    found_5: float
    found_10: float
    mrr: float  # 1 for first place, 1/2 for second, 1/3 for third... on average

    def __str__(self) -> str:
        top = f"first {self.found_1:.0%}   top 5 {self.found_5:.0%}   top 10 {self.found_10:.0%}"
        return f"{top}   MRR {self.mrr:.2f}"


def right_ones(question: dict, passages: Sequence[Passage]) -> set[int]:
    return {
        i
        for i, p in enumerate(passages)
        if any(p.path.endswith(a["path"]) and a["contains"] in p.text for a in question["answers"])
    }


def places(search: Search, questions: Sequence[dict], passages: Sequence[Passage]) -> list[int | None]:
    """For every question the place of the first right passage, or None if it isn't in the top 10."""
    result = []
    for question in questions:
        right = right_ones(question, passages)
        if not right:
            raise ValueError(f"No passage fits: {question['question']}")
        found = search(question["question"], 10)
        result.append(next((place for place, i in enumerate(found, 1) if i in right), None))
    return result


def score(found: Sequence[int | None]) -> Scores:
    def within(n: int) -> float:
        return sum(place is not None and place <= n for place in found) / len(found)

    return Scores(within(1), within(5), within(10), sum(1 / place for place in found if place) / len(found))


def main() -> None:
    """python -m viva.search.measure <project folder> <questions.json>"""
    folder, file = map(Path, sys.argv[1:3])
    questions = json.loads(file.read_text(encoding="utf-8"))["questions"]
    passages, _ = make_passages(read_folder(folder))
    # Only code: the documents of a project often explain the same thing, and that isn't a wrong answer
    passages = [p for p in passages if p.is_code]

    started = time.perf_counter()
    index = WordIndex(passages)
    print(f"{len(questions)} questions, {len(passages)} passages, index {time.perf_counter() - started:.2f} s\n")
    found = places(lambda q, n: [i for i, _ in index.search(q, n)], questions, passages)
    print(f"words    {score(found)}\n")
    for question, place in zip(questions, found, strict=True):
        if place is None or place > 5:
            print(f"  {place or '>10':>3}  {question['question']}")


if __name__ == "__main__":
    main()
