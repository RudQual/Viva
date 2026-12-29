"""Checks quotes. The most important few lines of Viva: a claim without a real quote doesn't count."""

import re
from bisect import bisect_right
from dataclasses import dataclass

from viva.sources.passages import Passage

_SAME = str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"', "–": "-", "—": "-", "\u00a0": " "})
MIN_LETTERS = 8  # "a" or "the" can be found in every text and proves nothing


@dataclass(frozen=True)
class Proof:
    """Words that really are in a file, and where."""

    path: str
    start: int
    end: int
    text: str


def _squeeze(text: str) -> tuple[str, list[int]]:
    """Text without the differences that don't matter (spaces, capitals, curly quotes), and where each letter was."""
    text = text.translate(_SAME)
    letters, places = [], []
    for match in re.finditer(r"\S+", text):
        if letters:
            letters.append(" ")
            places.append(match.start())
        for i, letter in enumerate(match[0], match.start()):
            low = letter.lower()
            letters.append(low if len(low) == 1 else letter)  # some letters become two when they are small
            places.append(i)
    return "".join(letters), places


def find(quote: str, text: str, min_letters: int = MIN_LETTERS) -> tuple[int, int] | None:
    """Where a quote begins and ends in a text, or None if it isn't there."""
    wanted, _ = _squeeze(quote.strip().strip("`\"'").strip())
    if len(re.sub(r"\W", "", wanted)) < min_letters:
        return None
    squeezed, places = _squeeze(text)
    at = squeezed.find(wanted)
    return (places[at], places[at + len(wanted) - 1] + 1) if at >= 0 else None


def prove(quote: str, passages: list[Passage]) -> Proof | None:
    """The lines of the project a quote comes from."""
    for passage in passages:
        found = find(quote, passage.text)
        if found:
            newlines = [i for i, letter in enumerate(passage.text) if letter == "\n"]
            first, last = (bisect_right(newlines, place) for place in (found[0], found[1] - 1))
            lines = passage.text.split("\n")[first : last + 1]
            return Proof(passage.path, passage.start + first, passage.start + last, "\n".join(lines))
    return None
