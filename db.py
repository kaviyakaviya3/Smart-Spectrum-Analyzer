"""SQLite helpers: one connection per request, schema creation, small query utilities."""
import sqlite3
from pathlib import Path

from flask import current_app, g

SCHEMA_PATH = Path(__file__).with_name("schema.sql")


def get_db() -> sqlite3.Connection:
    """Return the request-scoped SQLite connection (created lazily)."""
    if "db" not in g:
        conn = sqlite3.connect(current_app.config["DATABASE_PATH"], timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        g.db = conn
    return g.db


def close_db(_exc=None) -> None:
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def init_db(app) -> None:
    """Create all tables if they do not exist yet."""
    db_path = Path(app.config["DATABASE_PATH"])
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    try:
        conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        conn.commit()
    finally:
        conn.close()


def query_one(sql: str, params=()):
    return get_db().execute(sql, params).fetchone()


def query_all(sql: str, params=()):
    return get_db().execute(sql, params).fetchall()


def execute(sql: str, params=()) -> int:
    """Run a write statement, commit, and return the last inserted row id."""
    db = get_db()
    cur = db.execute(sql, params)
    db.commit()
    return cur.lastrowid
