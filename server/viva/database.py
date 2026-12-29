"""The connection to PostgreSQL."""

import logging
import time
from pathlib import Path

from pgvector.psycopg import register_vector
from psycopg import Connection
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

log = logging.getLogger(__name__)
MIGRATIONS = Path(__file__).parent / "migrations"
_LOCK = 814_201  # any number, as long as every server uses the same one


def migrate(url: str) -> None:
    """Brings the tables up to date. Safe when several servers start at the same time."""
    with Connection.connect(url) as db:
        db.execute("SELECT pg_advisory_xact_lock(%s)", (_LOCK,))
        db.execute("CREATE TABLE IF NOT EXISTS migrations (name text PRIMARY KEY)")
        done = {name for (name,) in db.execute("SELECT name FROM migrations")}
        for file in sorted(MIGRATIONS.glob("*.sql")):
            if file.name not in done:
                db.execute(file.read_text(encoding="utf-8"))
                db.execute("INSERT INTO migrations VALUES (%s)", (file.name,))
                log.info("migration %s is done", file.name)


def connect(url: str, size: int = 10) -> ConnectionPool:
    """`with pool.connection() as db:` is one transaction: everything in it happens, or nothing."""
    return ConnectionPool(
        url,
        min_size=1,
        max_size=size,
        timeout=10,
        kwargs={"row_factory": dict_row},
        configure=register_vector,
        open=True,
    )


def allowed(db: Connection, key: str, most: int, seconds: int) -> bool:
    """Counts something, and says if it's still within the limit. In the database, so all servers count together."""
    slot = int(time.time()) // seconds
    row = db.execute(
        "INSERT INTO limits VALUES (%s, %s, 1) ON CONFLICT (key, slot) DO UPDATE SET count = limits.count + 1 "
        "RETURNING count",
        (f"{key}/{seconds}", slot),
    ).fetchone()
    if row["count"] == 1:
        db.execute("DELETE FROM limits WHERE key = %s AND slot < %s", (f"{key}/{seconds}", slot))
    return row["count"] <= most
