import json
import re
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from app.db import Database
from app.errors import AppError

_WORD = re.compile(r"[A-Za-z][A-Za-z']{3,}")
_STOP = frozenset(
    """
    that this with from your have been were they them what when where which
    about into after before would could should there their while
    """.split()
)


@dataclass(frozen=True)
class Fact:
    id: str
    keywords: list[str]
    text: str


@dataclass(frozen=True)
class CustomerProfile:
    customer_id: str
    company_name: str
    persona: str
    handoff: str
    facts: tuple[Fact, ...]


class KnowledgeStore:
    """Draft and published customer facts. Attendee replies read published rows only."""

    def __init__(self, db: Database) -> None:
        self.db = db

    def seed_if_empty(self, path: Path) -> None:
        payload = json.loads(path.read_text(encoding="utf-8"))
        customer_id = payload["customer_id"]
        with self.db.transaction() as conn:
            existing = conn.execute(
                "SELECT 1 FROM customers WHERE customer_id = ?",
                (customer_id,),
            ).fetchone()
            if existing:
                return
            self._insert_customer(
                conn,
                customer_id=customer_id,
                company_name=payload["company_name"],
                persona=payload["persona"],
                handoff=payload["handoff"],
                facts=payload["facts"],
            )

    def add_customer(
        self,
        *,
        customer_id: str,
        company_name: str,
        persona: str,
        handoff: str,
        facts: list[dict],
    ) -> None:
        with self.db.transaction() as conn:
            self._insert_customer(
                conn,
                customer_id=customer_id,
                company_name=company_name,
                persona=persona,
                handoff=handoff,
                facts=facts,
            )

    def has_customer(self, customer_id: str) -> bool:
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT 1 FROM customers WHERE customer_id = ?",
                (customer_id,),
            ).fetchone()
        return row is not None

    def get_published(self, customer_id: str) -> CustomerProfile:
        return self._profile(customer_id, "published")

    def get_draft(self, customer_id: str) -> CustomerProfile:
        return self._profile(customer_id, "draft")

    def replace_draft(self, customer_id: str, facts: list[dict]) -> CustomerProfile:
        cleaned = [_normalize_fact(fact, index) for index, fact in enumerate(facts)]
        if len({fact.id for fact in cleaned}) != len(cleaned):
            raise AppError("invalid_fact", "Fact ids must be unique.", 400)
        with self.db.transaction() as conn:
            self._require(conn, customer_id)
            conn.execute(
                "DELETE FROM facts WHERE customer_id = ? AND channel = 'draft'",
                (customer_id,),
            )
            _write_facts(conn, customer_id, "draft", cleaned)
        return self.get_draft(customer_id)

    def append_paragraphs(self, customer_id: str, text: str) -> CustomerProfile:
        paragraphs = [part.strip() for part in re.split(r"\n\s*\n", text) if part.strip()]
        if not paragraphs:
            raise AppError("empty_upload", "Upload some plain text to add to the draft.", 400)
        with self.db.transaction() as conn:
            self._require(conn, customer_id)
            position = conn.execute(
                "SELECT COALESCE(MAX(position), -1) FROM facts WHERE customer_id = ? AND channel = 'draft'",
                (customer_id,),
            ).fetchone()[0]
            for paragraph in paragraphs:
                position += 1
                fact_id = f"upload-{uuid4().hex[:8]}"
                keywords = keywords_from_text(paragraph)
                conn.execute(
                    """
                    INSERT INTO facts (customer_id, fact_id, channel, position, keywords, text)
                    VALUES (?, ?, 'draft', ?, ?, ?)
                    """,
                    (customer_id, fact_id, position, json.dumps(keywords), paragraph),
                )
        return self.get_draft(customer_id)

    def publish(self, customer_id: str) -> CustomerProfile:
        with self.db.transaction() as conn:
            self._require(conn, customer_id)
            rows = conn.execute(
                """
                SELECT fact_id, position, keywords, text
                FROM facts
                WHERE customer_id = ? AND channel = 'draft'
                ORDER BY position
                """,
                (customer_id,),
            ).fetchall()
            conn.execute(
                "DELETE FROM facts WHERE customer_id = ? AND channel = 'published'",
                (customer_id,),
            )
            for row in rows:
                conn.execute(
                    """
                    INSERT INTO facts (customer_id, fact_id, channel, position, keywords, text)
                    VALUES (?, ?, 'published', ?, ?, ?)
                    """,
                    (customer_id, row["fact_id"], row["position"], row["keywords"], row["text"]),
                )
        return self.get_published(customer_id)

    def _profile(self, customer_id: str, channel: str) -> CustomerProfile:
        with self.db.transaction() as conn:
            customer = self._require(conn, customer_id)
            rows = conn.execute(
                """
                SELECT fact_id, keywords, text
                FROM facts
                WHERE customer_id = ? AND channel = ?
                ORDER BY position
                """,
                (customer_id, channel),
            ).fetchall()
        facts = tuple(
            Fact(id=row["fact_id"], keywords=json.loads(row["keywords"]), text=row["text"])
            for row in rows
        )
        return CustomerProfile(
            customer_id=customer_id,
            company_name=customer["company_name"],
            persona=customer["persona"],
            handoff=customer["handoff"],
            facts=facts,
        )

    def _require(self, conn, customer_id: str):
        row = conn.execute(
            "SELECT customer_id, company_name, persona, handoff FROM customers WHERE customer_id = ?",
            (customer_id,),
        ).fetchone()
        if row is None:
            raise AppError("customer_not_found", "Unknown customer.", 404)
        return row

    def _insert_customer(self, conn, *, customer_id, company_name, persona, handoff, facts) -> None:
        conn.execute(
            """
            INSERT INTO customers (customer_id, company_name, persona, handoff)
            VALUES (?, ?, ?, ?)
            """,
            (customer_id, company_name, persona, handoff),
        )
        normalized = [_normalize_fact(fact, index) for index, fact in enumerate(facts)]
        _write_facts(conn, customer_id, "draft", normalized)
        _write_facts(conn, customer_id, "published", normalized)


def profile_payload(profile: CustomerProfile, channel: str) -> dict:
    return {
        "customer_id": profile.customer_id,
        "company_name": profile.company_name,
        "persona": profile.persona,
        "handoff": profile.handoff,
        "channel": channel,
        "facts": [{"id": fact.id, "keywords": fact.keywords, "text": fact.text} for fact in profile.facts],
    }


def keywords_from_text(text: str) -> list[str]:
    found: list[str] = []
    for word in _WORD.findall(text.lower()):
        if word in _STOP or word in found:
            continue
        found.append(word)
        if len(found) == 8:
            break
    return found


def _normalize_fact(fact: dict, index: int) -> Fact:
    text = str(fact.get("text", "")).strip()
    if not text:
        raise AppError("empty_fact", "Each fact needs text.", 400)
    fact_id = str(fact.get("id") or f"fact-{index + 1}").strip()
    keywords = fact.get("keywords") or []
    if not isinstance(keywords, list):
        raise AppError("invalid_fact", "Keywords must be a list.", 400)
    return Fact(id=fact_id, keywords=[str(item) for item in keywords], text=text)


def _write_facts(conn, customer_id: str, channel: str, facts: list[Fact]) -> None:
    for position, fact in enumerate(facts):
        conn.execute(
            """
            INSERT INTO facts (customer_id, fact_id, channel, position, keywords, text)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (customer_id, fact.id, channel, position, json.dumps(fact.keywords), fact.text),
        )
