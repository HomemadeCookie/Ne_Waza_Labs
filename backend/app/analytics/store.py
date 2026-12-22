import json
from datetime import datetime, timezone

from app.db import Database


class AnalyticsStore:
    """Derived sentiment and topics only. Raw transcripts are not stored."""

    def __init__(self, db: Database) -> None:
        self.db = db

    def upsert(
        self,
        *,
        session_id: str,
        turn_id: str,
        customer_id: str,
        sentiment: str,
        topics: list[str],
        interaction_at: str | None = None,
    ) -> None:
        stamped = interaction_at or datetime.now(timezone.utc).isoformat()
        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO analytics_turns (
                    session_id, turn_id, customer_id, sentiment, topics, interaction_at
                )
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(session_id, turn_id) DO UPDATE SET
                    sentiment = excluded.sentiment,
                    topics = excluded.topics,
                    customer_id = excluded.customer_id
                """,
                (session_id, turn_id, customer_id, sentiment, json.dumps(topics), stamped),
            )

    def feed(self, customer_id: str, cursor: int, limit: int) -> tuple[list[dict], int]:
        with self.db.transaction() as conn:
            rows = conn.execute(
                """
                SELECT
                    a.id,
                    a.session_id,
                    a.turn_id,
                    a.customer_id,
                    a.sentiment,
                    a.topics,
                    a.interaction_at,
                    (
                        SELECT COUNT(*)
                        FROM analytics_turns AS earlier
                        WHERE earlier.session_id = a.session_id AND earlier.id <= a.id
                    ) AS session_turn_count
                FROM analytics_turns AS a
                WHERE a.customer_id = ? AND a.id > ?
                ORDER BY a.id
                LIMIT ?
                """,
                (customer_id, cursor, limit),
            ).fetchall()
        updates = [
            {
                "session_id": row["session_id"],
                "turn_id": row["turn_id"],
                "customer_id": row["customer_id"],
                "sentiment": row["sentiment"],
                "topics": json.loads(row["topics"]),
                "interaction_at": row["interaction_at"],
                "session_turn_count": row["session_turn_count"],
            }
            for row in rows
        ]
        next_cursor = rows[-1]["id"] if rows else cursor
        return updates, next_cursor

    def count_for_turn(self, session_id: str, turn_id: str) -> int:
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM analytics_turns WHERE session_id = ? AND turn_id = ?",
                (session_id, turn_id),
            ).fetchone()
        return int(row["n"])
