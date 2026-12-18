"""SQLite access: one connection per request, explicit transactions."""
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from flask import current_app, g

sqlite3.register_adapter(datetime, lambda d: d.isoformat(sep=" ", timespec="seconds"))
sqlite3.register_converter("DATETIME", lambda b: datetime.fromisoformat(b.decode()))

SCHEMA = Path(__file__).with_name("schema.sql")
TABLES = ("notifications", "payments", "surveys", "prescriptions", "appointments", "doctors", "users")


def connect(path):
    # isolation_level=None: autocommit, and we open transactions ourselves (see `transaction`).
    conn = sqlite3.connect(path, detect_types=sqlite3.PARSE_DECLTYPES, isolation_level=None, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def get_db():
    if "db" not in g:
        g.db = connect(current_app.config["DATABASE"])
    return g.db


def close_db(_exc=None):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def init_schema(conn):
    conn.executescript(SCHEMA.read_text())


def drop_all(conn):
    for table in TABLES:
        conn.execute(f"DROP TABLE IF EXISTS {table}")


@contextmanager
def transaction(conn):
    """Run a block as one write transaction. BEGIN IMMEDIATE takes the write lock up front,
    so two people can never book the same slot at the same moment."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")
