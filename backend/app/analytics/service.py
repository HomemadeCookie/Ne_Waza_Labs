import logging
import re
import threading

from app.analytics.store import AnalyticsStore

logger = logging.getLogger("ne_waza")

_POSITIVE = frozenset(
    {"love", "loved", "great", "thanks", "thank", "good", "wonderful", "amazing", "happy", "glad"}
)
_NEGATIVE = frozenset(
    {"bad", "hate", "hated", "terrible", "awful", "disappointed", "worst", "angry", "poor"}
)
_TOPIC_RULES = (
    ("hours", frozenset({"hours", "open", "close", "closing"})),
    ("location", frozenset({"where", "address", "located", "location"})),
    ("history", frozenset({"founded", "founding", "history", "started", "story"})),
    ("menu", frozenset({"coffee", "latte", "drink", "roast", "beans"})),
    ("greeting", frozenset({"hello", "hi", "hey", "thanks", "thank"})),
)


def classify_turn(text: str) -> tuple[str, list[str]]:
    tokens = set(re.findall(r"[a-z']+", text.lower()))
    positive = tokens & _POSITIVE
    negative = tokens & _NEGATIVE
    if positive and negative:
        sentiment = "unclear"
    elif positive:
        sentiment = "positive"
    elif negative:
        sentiment = "negative"
    elif len(tokens) <= 2:
        sentiment = "unclear"
    else:
        sentiment = "neutral"
    topics = [name for name, words in _TOPIC_RULES if tokens & words]
    return sentiment, topics or ["general"]


class AnalyticsService:
    """Classify finalized attendee turns off the reply path."""

    def __init__(self, store: AnalyticsStore, classifier=classify_turn) -> None:
        self.store = store
        self.classifier = classifier

    def schedule(self, *, session_id: str, turn_id: str, customer_id: str, text: str) -> None:
        threading.Thread(
            target=self._run,
            kwargs={
                "session_id": session_id,
                "turn_id": turn_id,
                "customer_id": customer_id,
                "text": text,
            },
            daemon=True,
            name="ne-waza-analytics",
        ).start()

    def _run(self, *, session_id: str, turn_id: str, customer_id: str, text: str) -> None:
        try:
            sentiment, topics = self.classifier(text)
        except Exception:
            logger.warning("analytics unavailable session=%s turn=%s", session_id, turn_id)
            sentiment, topics = "unavailable", ["unavailable"]
        self.store.upsert(
            session_id=session_id,
            turn_id=turn_id,
            customer_id=customer_id,
            sentiment=sentiment,
            topics=topics,
        )
