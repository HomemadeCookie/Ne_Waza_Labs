import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS customers (
    customer_id TEXT PRIMARY KEY,
    company_name TEXT NOT NULL,
    persona TEXT NOT NULL,
    handoff TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS facts (
    customer_id TEXT NOT NULL,
    fact_id TEXT NOT NULL,
    channel TEXT NOT NULL CHECK (channel IN ('draft', 'published')),
    position INTEGER NOT NULL,
    keywords TEXT NOT NULL,
    text TEXT NOT NULL,
    PRIMARY KEY (customer_id, fact_id, channel)
);

CREATE TABLE IF NOT EXISTS analytics_turns (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    turn_id TEXT NOT NULL,
    customer_id TEXT NOT NULL,
    sentiment TEXT NOT NULL,
    topics TEXT NOT NULL,
    interaction_at TEXT NOT NULL,
    UNIQUE (session_id, turn_id)
);
"""


class Database:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        with self.lock:
            self.conn.executescript(SCHEMA)
            self.conn.commit()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self.lock:
            try:
                yield self.conn
                self.conn.commit()
            except Exception:
                self.conn.rollback()
                raise
