import json
import re

from app.prompts import PROFILE_MARKER

_TOKEN = re.compile(r"[a-z0-9']+")
_STOP = frozenset(
    """
    a an the and or but if in on of for to with from at by is are was were be
    it this that those these you your our we they them i me my do does did
    what when where which who why how about into over
    """.split()
)
_REPEAT = frozenset(
    {
        "can you repeat that",
        "repeat that",
        "say that again",
        "what did you just say",
    }
)
_BANTER_EXACT = frozenset(
    {
        "hi",
        "hey",
        "hello",
        "thanks",
        "thank you",
        "good morning",
        "good afternoon",
        "good evening",
    }
)
_QUESTION_STARTS = (
    "who",
    "what",
    "when",
    "where",
    "why",
    "how",
    "do ",
    "does ",
    "can ",
    "is ",
    "are ",
    "which ",
)


class FixtureLlm:
    """Deterministic replies from the published profile. No network and no key.

    The UI should label this mode. It is not the scripted browser fallback.
    """

    name = "fixture"
    label = "Fixture mode"

    async def generate(self, messages: list[dict[str, str]]) -> str:
        return reply_from_messages(messages)


def reply_from_messages(messages: list[dict[str, str]]) -> str:
    system = next(message["content"] for message in messages if message["role"] == "system")
    profile = json.loads(system.rsplit(PROFILE_MARKER, 1)[1].strip())
    history: list[tuple[str, str]] = []
    pending_user: str | None = None
    for message in messages:
        if message["role"] == "user":
            pending_user = message["content"]
        elif message["role"] == "assistant" and pending_user is not None:
            history.append((pending_user, message["content"]))
            pending_user = None
    current = messages[-1]["content"].strip()
    normalized = " ".join(current.lower().split())
    bare = normalized.rstrip("?.!")

    if bare in _REPEAT:
        if history:
            return history[-1][1]
        return "This conversation doesn't have an earlier reply yet."

    best_text = ""
    best_score = 0
    question_tokens = _content_tokens(normalized)
    for fact in profile["facts"]:
        score = 0
        for keyword in fact.get("keywords", []):
            needle = keyword.lower().strip()
            if needle and needle in normalized:
                score += 2 + len(needle.split())
        if score == 0:
            overlap = question_tokens & _content_tokens(fact["text"])
            if len(overlap) >= 2:
                score = len(overlap) + 1
        if score > best_score:
            best_score = score
            best_text = fact["text"]

    if best_text and best_score >= 3:
        return best_text

    if _is_banter(bare):
        return _banter(profile["company_name"])

    if _is_company_question(normalized):
        return f"I don't have that published detail. Please {profile['handoff']}."

    return _banter(profile["company_name"])


def _content_tokens(text: str) -> set[str]:
    return {token for token in _TOKEN.findall(text.lower()) if token not in _STOP and len(token) > 2}


def _is_banter(bare: str) -> bool:
    if bare in _BANTER_EXACT:
        return True
    return bare.startswith("how are you")


def _is_company_question(normalized: str) -> bool:
    if "?" in normalized:
        return True
    return any(normalized.startswith(prefix) for prefix in _QUESTION_STARTS)


def _banter(company_name: str) -> str:
    return (
        f"Good to hear from you. Ask me something about {company_name} "
        "and I'll answer from what we've published."
    )
