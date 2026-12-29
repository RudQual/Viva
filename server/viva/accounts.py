"""Accounts and logins."""

import base64
import hashlib
import hmac
import secrets

from psycopg import Connection

DAYS = 30
_COST = {"n": 2**15, "r": 8, "p": 1, "maxmem": 2**26}


def _slow_hash(password: str, salt: bytes) -> bytes:
    """scrypt is slow and needs a lot of memory on purpose: guessing millions of passwords gets expensive."""
    return hashlib.scrypt(password.encode(), salt=salt, **_COST)


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    return ".".join(base64.b64encode(part).decode() for part in (salt, _slow_hash(password, salt)))


def is_password(password: str, stored: str) -> bool:
    salt, wanted = (base64.b64decode(part) for part in stored.split("."))
    return hmac.compare_digest(_slow_hash(password, salt), wanted)


_NOBODY = hash_password(secrets.token_hex())


def register(db: Connection, email: str, password: str) -> str | None:
    """The id of the new account, or None if there is one already."""
    row = db.execute(
        "INSERT INTO users (email, password) VALUES (%s, %s) ON CONFLICT DO NOTHING RETURNING id",
        (email, hash_password(password)),
    ).fetchone()
    return row and str(row["id"])


def check(db: Connection, email: str, password: str) -> str | None:
    row = db.execute("SELECT id, password FROM users WHERE email = %s", (email,)).fetchone()
    # Without an account the same work is done, so the time doesn't tell who has one
    right = is_password(password, row["password"] if row else _NOBODY)
    return str(row["id"]) if row and right else None


def _hash(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


def log_in(db: Connection, user_id: str) -> str:
    token = secrets.token_urlsafe(32)
    db.execute("DELETE FROM logins WHERE user_id = %s AND expires_at < now()", (user_id,))
    db.execute("INSERT INTO logins VALUES (%s, %s, now() + make_interval(days => %s))", (_hash(token), user_id, DAYS))
    return token


def who(db: Connection, token: str) -> dict | None:
    return db.execute(
        "SELECT u.id::text, u.email FROM logins l JOIN users u ON u.id = l.user_id "
        "WHERE l.token_hash = %s AND l.expires_at > now()",
        (_hash(token),),
    ).fetchone()


def log_out(db: Connection, token: str) -> None:
    db.execute("DELETE FROM logins WHERE token_hash = %s", (_hash(token),))
