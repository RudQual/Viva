"""Interviews: keeps track of who was asked what, and decides what the browser may know.

What a good answer has (the points) stays on the server until the question is over.
"""

from collections.abc import Callable
from dataclasses import asdict

from psycopg import Connection
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool
from pydantic import TypeAdapter

from viva.interview.interviewer import Interviewer, Marks, NoProof, Point, Question, Topic, Verdict
from viva.interview.level import Answered, next_level, skill, topic_order
from viva.llm.client import Model
from viva.projects import Library
from viva.sources.passages import Passage

_POINTS = TypeAdapter(tuple[Point, ...])
_MARKS = TypeAdapter(Marks)
MAX_PASSAGE_LETTERS = 9_000


class Refused(Exception):
    """The request makes no sense right now. The text is for the person."""

    def __init__(self, message: str, status: int = 409):
        super().__init__(message)
        self.status = status


class Interviews:
    def __init__(self, pool: ConnectionPool, library: Library, model_for: Callable[[str], Model]):
        self._pool = pool
        self._library = library
        self._model_for = model_for

    # ---- Reading ----

    def _load(self, db: Connection, user_id: str, interview_id: str) -> tuple[dict, list[dict]]:
        interview = db.execute(
            "SELECT i.id::text, i.project_id::text, p.name AS project, i.topics, i.length, i.finished_at "
            "FROM interviews i JOIN projects p ON p.id = i.project_id WHERE i.id = %s AND i.user_id = %s",
            (interview_id, user_id),
        ).fetchone()
        if not interview:
            raise Refused("There is no such interview.", 404)
        questions = db.execute(
            "SELECT position, topic, level, text, points FROM questions WHERE interview_id = %s ORDER BY position",
            (interview_id,),
        ).fetchall()
        answers = db.execute(
            "SELECT position, round, text, marks FROM answers WHERE interview_id = %s ORDER BY position, round",
            (interview_id,),
        ).fetchall()
        for q in questions:
            q["points"] = _POINTS.validate_python(q["points"])
            q["answers"] = [a["text"] for a in answers if a["position"] == q["position"]]
            marked = [a["marks"] for a in answers if a["position"] == q["position"] and a["marks"]]
            q["marks"] = _MARKS.validate_python(marked[-1]) if marked else None
            q["state"] = self._state(len(q["answers"]), len(marked), q["marks"])
        return interview, questions

    @staticmethod
    def _state(answers: int, marked: int, marks: Marks | None) -> str:
        if answers > marked:
            return "marking"
        if not marks:
            return "asked"
        return "follow_up" if marks.follow_up else "done"

    @staticmethod
    def _answered(questions: list[dict]) -> list[Answered]:
        return [Answered(q["topic"], q["level"], q["marks"].mark) for q in questions if q["state"] == "done"]

    def show(self, user_id: str, interview_id: str) -> dict:
        with self._pool.connection() as db:
            interview, questions = self._load(db, user_id, interview_id)
        answered = self._answered(questions)
        topics = []
        for i, topic in enumerate(interview["topics"]):
            marks = [a for a in answered if a.topic == i]
            level = skill(answered, i)
            topics.append({"name": topic["name"], "questions": len(marks)} | ({"level": level.shown} if marks else {}))
        overall = skill(answered)
        return {
            "id": interview["id"],
            "project": {"id": interview["project_id"], "name": interview["project"]},
            "length": interview["length"],
            "finished": interview["finished_at"] is not None,
            "level": overall.shown if answered else None,
            "unsure": round(overall.unsure, 1) if answered else None,
            "topics": topics,
            "questions": [self._visible(q) for q in questions],
        }

    @staticmethod
    def _visible(q: dict) -> dict:
        """What the browser may know about a question."""
        done = q["state"] == "done"
        points = []
        for point, marked in zip(q["points"], q["marks"].points if q["marks"] else [], strict=False):
            row = {"verdict": marked.verdict, "words": marked.words, "hinted": marked.hinted}
            if done or marked.verdict == Verdict.full:
                row |= {"text": point.text, "note": marked.note, "proof": asdict(point.proof)}
            points.append(row)
        return {
            "position": q["position"],
            "topic": q["topic"],
            "level": q["level"],
            "text": q["text"],
            "state": q["state"],
            "answers": q["answers"],
            "points": points,
            "mark": q["marks"].mark if done else None,
            "follow_up": q["marks"].follow_up if q["state"] == "follow_up" else "",
        }

    def all(self, user_id: str) -> list[dict]:
        with self._pool.connection() as db:
            return db.execute(
                "SELECT i.id::text, p.name AS project, i.length, i.created_at, i.finished_at IS NOT NULL AS finished "
                "FROM interviews i JOIN projects p ON p.id = i.project_id "
                "WHERE i.user_id = %s ORDER BY i.created_at DESC LIMIT 50",
                (user_id,),
            ).fetchall()

    # ---- Asking ----

    def start(self, user_id: str, project_id: str, length: int) -> str:
        with self._pool.connection() as db:
            project = db.execute(
                "SELECT status FROM projects WHERE id = %s AND user_id = %s", (project_id, user_id)
            ).fetchone()
        if not project:
            raise Refused("There is no such project.", 404)
        if project["status"] != "ready":
            raise Refused("This project isn't ready yet.")

        # No connection is held while the model thinks: that takes seconds, and there are only a few connections
        topics = Interviewer(self._model_for(user_id)).plan(
            self._library.overview(project_id),
            lambda query: self._library.search(project_id, query),
            count=min(6, length),
        )
        with self._pool.connection() as db:
            row = db.execute(
                "INSERT INTO interviews (project_id, user_id, topics, length) VALUES (%s, %s, %s, %s) RETURNING id",
                (project_id, user_id, Jsonb([asdict(t) for t in topics]), length),
            ).fetchone()
        return str(row["id"])

    def next(self, user_id: str, interview_id: str) -> None:
        """Asks the next question. Asking twice for it gives the same one."""
        with self._pool.connection() as db:
            interview, questions = self._load(db, user_id, interview_id)
        if interview["finished_at"] or (questions and questions[-1]["state"] != "done"):
            return
        answered = self._answered(questions)
        interviewer = Interviewer(self._model_for(user_id))
        order = topic_order(answered, len(interview["topics"]))[:3]
        for number in order:
            topic = Topic(**interview["topics"][number])
            try:
                question = interviewer.question(
                    topic,
                    next_level(answered, number),
                    self._passages(interview["project_id"], topic, questions),
                    [q["text"] for q in questions],
                )
                break
            except NoProof:  # there may be too little about this topic, so take another one
                if number == order[-1]:
                    raise
        with self._pool.connection() as db:
            db.execute(
                "INSERT INTO questions VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
                (
                    interview_id,
                    len(questions) + 1,
                    number,
                    question.level,
                    question.text,
                    Jsonb(_POINTS.dump_python(question.points, mode="json")),
                ),
            )

    def _passages(self, project_id: str, topic: Topic, questions: list[dict]) -> list[Passage]:
        """What the question will be about. Places that weren't used yet come first."""
        found = self._library.search(project_id, f"{topic.search} {topic.name}", 10)
        used = {(p.proof.path, p.proof.start) for q in questions for p in q["points"]}
        found.sort(key=lambda p: any(p.path == path and p.start <= line <= p.end for path, line in used))
        chosen, letters = [], 0
        for passage in found[:6]:
            letters += len(passage.text)
            if chosen and letters > MAX_PASSAGE_LETTERS:
                break
            chosen.append(passage)
        return chosen

    # ---- Marking ----

    def answer(self, user_id: str, interview_id: str, position: int, text: str) -> None:
        with self._pool.connection() as db:
            # A server that stopped while marking left an answer without marks. It may be given again
            db.execute(
                "DELETE FROM answers a USING interviews i WHERE a.interview_id = i.id AND i.id = %s "
                "AND i.user_id = %s AND a.marks IS NULL AND a.created_at < now() - interval '5 minutes'",
                (interview_id, user_id),
            )
            interview, questions = self._load(db, user_id, interview_id)
            q = next((q for q in questions if q["position"] == position), None)
            if not q or q["state"] not in ("asked", "follow_up"):
                raise Refused("This question was already answered.")
            round_ = 1 if q["state"] == "asked" else 2
            # Written down before marking. When two requests come at once, only one can be first
            row = db.execute(
                "INSERT INTO answers (interview_id, position, round, text) VALUES (%s, %s, %s, %s) "
                "ON CONFLICT DO NOTHING RETURNING round",
                (interview_id, position, round_, text),
            ).fetchone()
            if not row:
                raise Refused("This question was already answered.")

        question = Question(q["text"], q["level"], q["points"])
        interviewer = Interviewer(self._model_for(user_id))
        try:
            if round_ == 1:
                marks = interviewer.mark(question, text)
            else:
                marks = interviewer.mark_follow_up(question, q["marks"], text)
        except BaseException:
            with self._pool.connection() as db:  # not marked, so it can be sent again
                db.execute(
                    "DELETE FROM answers WHERE interview_id = %s AND position = %s AND round = %s AND marks IS NULL",
                    (interview_id, position, round_),
                )
            raise
        with self._pool.connection() as db:
            db.execute(
                "UPDATE answers SET marks = %s WHERE interview_id = %s AND position = %s AND round = %s",
                (Jsonb(_MARKS.dump_python(marks, mode="json")), interview_id, position, round_),
            )
            if position == interview["length"] and not marks.follow_up:
                db.execute("UPDATE interviews SET finished_at = now() WHERE id = %s", (interview_id,))
