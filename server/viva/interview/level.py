"""Works out how good somebody is, and which question to ask next.

The idea comes from tests like the GRE, where everybody gets different questions (item response theory).
Skill and difficulty are on the same scale. When they are equal, half of the answer is expected to be right.
A right answer to a hard question says more than one to an easy question.
"""

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

LEVELS = (1, 2, 3, 4, 5)
_SKILL = np.linspace(-1, 7, 161)  # all the skills we think are possible
_START = np.exp(-0.5 * ((_SKILL - 2.5) / 1.5) ** 2)  # before the first answer: probably in the middle
STEEP = 1.2
ELSEWHERE = 0.35  # an answer about another topic says something too, but less


@dataclass(frozen=True)
class Answered:
    topic: int
    level: int
    mark: float  # from 0 to 1


@dataclass(frozen=True)
class Skill:
    value: float
    unsure: float  # the real skill is within this distance about two times out of three

    @property
    def shown(self) -> float:
        return round(min(max(self.value, 0), 5), 1)


def expected(skill: np.ndarray | float, level: float) -> np.ndarray | float:
    """The mark we expect from somebody with this skill."""
    return 1 / (1 + np.exp(-STEEP * (skill - level)))


def skill(answers: Sequence[Answered], topic: int | None = None) -> Skill:
    """Starts with every skill possible, and makes those less likely that don't fit the answers."""
    likely = np.log(_START)
    for answer in answers:
        weight = 1.0 if topic is None or answer.topic == topic else ELSEWHERE
        right = expected(_SKILL, answer.level)
        likely += weight * (answer.mark * np.log(right) + (1 - answer.mark) * np.log(1 - right))
    likely = np.exp(likely - likely.max())
    likely /= likely.sum()
    value = float((likely * _SKILL).sum())
    return Skill(value, float(np.sqrt((likely * (_SKILL - value) ** 2).sum())))


def topic_order(answers: Sequence[Answered], topics: int) -> list[int]:
    """Which topic is next. Every topic gets a turn. After that, the one we know the least about."""
    asked = [sum(a.topic == topic for a in answers) for topic in range(topics)]
    return sorted(range(topics), key=lambda t: (asked[t], -skill(answers, t).unsure, t))


def next_level(answers: Sequence[Answered], topic: int) -> int:
    """A question that person will probably get a bit more than half right: not boring, not hopeless."""
    now = skill(answers, topic).value
    return min(LEVELS, key=lambda level: (abs(float(expected(now, level)) - 0.6), level))
