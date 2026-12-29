"""How good are the marks? Compares them with marks that are known to be right.

python -m viva.interview.measure <project folder> <answers.json>
"""

import json
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from viva.llm.client import HttpModel, Model
from viva.settings import settings
from viva.sources.files import read_folder
from viva.sources.passages import Passage, make_passages

from .interviewer import Interviewer, Marks, Point, Question, Verdict
from .proof import prove


def load(file: Path, passages: list[Passage]) -> list[tuple[Question, dict]]:
    """Every answer with its question. Fails when a quote isn't in the project any more."""
    result = []
    for q in json.loads(file.read_text(encoding="utf-8"))["questions"]:
        points = []
        for p in q["points"]:
            proof = prove(p["quote"], [x for x in passages if x.path.endswith(p["path"])])
            if not proof:
                raise ValueError(f"Not in the project: {p['quote']}")
            points.append(Point(p["point"], proof))
        question = Question(q["question"], 3, tuple(points))
        result += [(question, answer) for answer in q["answers"]]
    return result


def f1(pairs: list[tuple[str, str]], kind: str) -> float:
    """Finds the balance between "marked too often" and "marked too rarely"."""
    right = sum(want == got == kind for want, got in pairs)
    either = sum((want == kind) + (got == kind) for want, got in pairs)
    return 2 * right / either if either else 0.0


def kappa(pairs: list[tuple[str, str]]) -> float:
    """Agreement that isn't luck: 0 is guessing, 1 is perfect."""
    n = len(pairs)
    same = sum(want == got for want, got in pairs) / n
    wants, gots = Counter(w for w, _ in pairs), Counter(g for _, g in pairs)
    luck = sum(wants[k] * gots[k] for k in wants) / n**2
    return (same - luck) / (1 - luck) if luck < 1 else 1.0


def run(model: Model, cases: list[tuple[Question, dict]], at_once: int = 1) -> list[Marks]:
    interviewer = Interviewer(model)
    with ThreadPoolExecutor(at_once) as pool:
        return list(pool.map(lambda case: interviewer.mark(case[0], case[1]["text"]), cases))


def main() -> None:
    passages, _ = make_passages(read_folder(Path(sys.argv[1])))
    cases = load(Path(sys.argv[2]), passages)
    model = HttpModel(settings().model_url, settings().model_name, settings().model_key, timeout=120)
    started = time.perf_counter()
    marks = run(model, cases, at_once=int(sys.argv[3]) if len(sys.argv) > 3 else 1)
    seconds = time.perf_counter() - started

    pairs, off = [], []
    for (question, answer), got in zip(cases, marks, strict=True):
        wanted = answer["verdicts"]
        rows = list(zip(wanted, [p.verdict.value for p in got.points], strict=True))
        pairs += rows
        value = {"full": 1.0, "partly": 0.5}
        off.append(abs(got.mark - sum(value.get(v, 0) for v in wanted) / len(wanted)))
        for (want, have), point in zip(rows, question.points, strict=True):
            if want != have:
                print(f"{want:>8} but got {have:<8} [{answer['kind']}] {point.text}\n{'':18}{answer['text'][:150]}")

    kinds = [v.value for v in Verdict]
    print(f"\n{len(cases)} answers, {len(pairs)} points, {seconds / len(cases):.1f} s for each answer")
    print(f"same verdict      {sum(w == g for w, g in pairs) / len(pairs):.0%}   kappa {kappa(pairs):.2f}")
    print(f"mark is off by    {sum(off) / len(off):.2f} of 1")
    print(f"without proof     {sum(m.unproven for m in marks)} verdicts thrown away")
    print("F1  " + "   ".join(f"{k} {f1(pairs, k):.2f}" for k in kinds))
    gifts = sum(w in ("missing", "wrong") and g in ("full", "partly") for w, g in pairs)
    print(f"points given for nothing: {gifts}")


if __name__ == "__main__":
    main()
