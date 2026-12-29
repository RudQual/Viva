"""Projects: reading them once, and searching them afterwards."""

import logging
import math
import re
import threading
from collections import OrderedDict
from collections.abc import Callable, Sequence
from typing import Protocol

import numpy as np
from psycopg_pool import ConnectionPool

from viva.search.combine import WEIGHTS, combine
from viva.search.words import WordIndex
from viva.sources.files import SourceError, SourceFile
from viva.sources.passages import Passage, make_passages

log = logging.getLogger(__name__)
_TEST = re.compile(r"(^|/)(tests?|__tests__|spec)/|[._-](test|spec)\.\w+$|(^|/)test_", re.I)


class Meanings(Protocol):
    """Turns texts into numbers. The real one is `viva.search.meaning.Meaning`."""

    def question(self, text: str) -> np.ndarray: ...
    def passages(self, passages: Sequence[Passage]) -> np.ndarray: ...


def read(
    pool: ConnectionPool, project_id: str, load: Callable[[], list[SourceFile]], meaning: Meanings | None = None
) -> None:
    """Runs in the background, because a big project takes a while. The page asks how it's going."""
    try:
        files = load()
        passages, secrets = make_passages(files)
        numbers = meaning.passages(passages) if meaning else [None] * len(passages)
        with pool.connection() as db:
            with db.cursor().copy(
                "COPY passages (project_id, position, path, start_line, end_line, title, text, is_code, about, "
                "meaning) FROM STDIN"
            ) as copy:
                for i, p in enumerate(passages):
                    copy.write_row(
                        (project_id, i, p.path, p.start, p.end, p.title, p.text, p.is_code, p.about, numbers[i])
                    )
            db.execute(
                "UPDATE projects SET status = 'ready', files = %s, secrets = %s WHERE id = %s",
                (len(files), secrets, project_id),
            )
    except Exception as error:
        known = isinstance(error, SourceError)
        if not known:
            log.exception("project %s can't be read", project_id)
        problem = str(error) if known else "Something went wrong while reading this project. Please try again."
        with pool.connection() as db:
            db.execute("UPDATE projects SET status = 'failed', problem = %s WHERE id = %s", (problem, project_id))


def give_up_on_old_ones(pool: ConnectionPool) -> None:
    """A server that stopped in the middle left projects that would be 'reading' for ever."""
    with pool.connection() as db:
        db.execute(
            "UPDATE projects SET status = 'failed', problem = 'That was interrupted. Please add it again.' "
            "WHERE status = 'reading' AND created_at < now() - interval '10 minutes'"
        )


class Library:
    """Keeps the search index of the last projects in memory. They never change after reading."""

    def __init__(self, pool: ConnectionPool, meaning: Meanings | None = None, keep: int = 20):
        self._pool = pool
        self._meaning = meaning
        self._keep = keep
        self._ready: OrderedDict[str, tuple[list[Passage], WordIndex]] = OrderedDict()
        self._lock = threading.Lock()

    def _get(self, project_id: str) -> tuple[list[Passage], WordIndex]:
        with self._lock:
            if project_id in self._ready:
                self._ready.move_to_end(project_id)
                return self._ready[project_id]
        with self._pool.connection() as db:
            rows = db.execute(
                "SELECT path, start_line, end_line, title, text, is_code, about FROM passages "
                "WHERE project_id = %s ORDER BY position",
                (project_id,),
            ).fetchall()
        passages = [Passage(*row.values()) for row in rows]
        entry = (passages, WordIndex(passages))
        with self._lock:
            self._ready[project_id] = entry
            while len(self._ready) > self._keep:
                self._ready.popitem(last=False)
        return entry

    def search(self, project_id: str, query: str, count: int = 6) -> list[Passage]:
        passages, index = self._get(project_id)
        by_words = [i for i, _ in index.search(query, 50)]
        by_meaning = self._by_meaning(project_id, query, 50) if self._meaning else []
        found = [passages[i] for i in combine(by_words, by_meaning, count=count * 4, weights=WEIGHTS)]
        # Questions are about how the project works. Tests only come when there is nothing better
        about_tests = "test" in query.lower()
        found.sort(key=lambda p: bool(_TEST.search(p.path)) and not about_tests)
        return found[:count]

    def _by_meaning(self, project_id: str, query: str, count: int) -> list[int]:
        numbers = self._meaning.question(query)
        with self._pool.connection() as db:
            # Compares with every passage of the project. For a few thousand that takes milliseconds, and it's exact
            rows = db.execute(
                "SELECT position FROM passages WHERE project_id = %s AND meaning IS NOT NULL "
                "ORDER BY meaning <=> %s LIMIT %s",
                (project_id, numbers, count),
            ).fetchall()
        return [row["position"] for row in rows]

    def overview(self, project_id: str, letters: int = 12_000) -> str:
        """What a person would look at first: the readme, and which files there are."""
        passages, _ = self._get(project_id)
        readme = [p for p in passages if re.fullmatch(r"readme\.(md|txt|rst)", p.path, re.I)]
        text = "\n\n".join(p.text for p in readme)[: letters // 3]
        files: dict[str, list[str]] = {}
        for p in passages:
            if not _TEST.search(p.path):
                files.setdefault(p.path, []).append(p.title)
        # Code first: a project can have more documents than fit
        order = sorted(files, key=lambda path: (path.endswith((".md", ".txt", ".css")), path))
        lines = [f"{path}: {', '.join(dict.fromkeys(files[path]))}"[:160] for path in order]
        # When that's too much, take from all over the project instead of only the first folders
        length = sum(len(line) + 1 for line in lines)
        lines = lines[:: math.ceil(length / (letters - len(text)))] if length else []
        return f"{text}\n\nFiles and what is in them:\n" + "\n".join(lines)
