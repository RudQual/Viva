"""How good is the search? Asks questions where the right passage is known."""

import json
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from viva.sources.files import read_folder
from viva.sources.passages import Passage, make_passages

from .combine import WEIGHTS, combine
from .meaning import Meaning, nearest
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
    """python -m viva.search.measure <project folder> <questions.json> [folder of the model for meaning]"""
    folder, file = map(Path, sys.argv[1:3])
    questions = json.loads(file.read_text(encoding="utf-8"))["questions"]
    passages, _ = make_passages(read_folder(folder))
    # Only code: the documents of a project often explain the same thing, and that isn't a wrong answer
    passages = [p for p in passages if p.is_code]

    print(f"{len(questions)} questions, {len(passages)} passages\n")
    index = WordIndex(passages)

    def by_words(question: str, count: int) -> list[int]:
        return [i for i, _ in index.search(question, count)]

    found = places(by_words, questions, passages)
    print(f"words    {score(found)}")
    if len(sys.argv) > 3:
        meaning = Meaning(Path(sys.argv[3]))
        started = time.perf_counter()
        numbers = meaning.passages(passages)
        seconds = time.perf_counter() - started

        def by_meaning(question: str, count: int) -> list[int]:
            return nearest(meaning.question(question), numbers, count)

        def by_both(question: str, count: int) -> list[int]:
            return combine(by_words(question, 50), by_meaning(question, 50), count=count, weights=WEIGHTS)

        print(f"meaning  {score(places(by_meaning, questions, passages))}")
        found = places(by_both, questions, passages)
        print(f"both     {score(found)}\n\nturning the passages into numbers took {seconds:.0f} s")
    print("\nNot in the top 5 of the last one:")
    for question, place in zip(questions, found, strict=True):
        if place is None or place > 5:
            print(f"  {place or '>10':>3}  {question['question']}")


if __name__ == "__main__":
    main()
