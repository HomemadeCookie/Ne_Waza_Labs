import re

from app.conversation.schemas import WordTiming

_TOKEN = re.compile(r"[A-Za-z0-9']+(?:\.[A-Za-z0-9']+)*|[,.;:!?]")
_VOWELS = re.compile(r"[aeiouy]+")
_PAUSE_MS = {",": 140, ";": 180, ":": 180, ".": 220, "!": 220, "?": 240}
_GAP_MS = 50
_MS_PER_SYLLABLE = 160
_MIN_WORD_MS = 120


def syllables(word: str) -> int:
    letters = re.sub(r"[^a-z]", "", word.lower())
    if not letters:
        return 1
    count = len(_VOWELS.findall(letters))
    if letters.endswith("e") and not letters.endswith("le") and count > 1:
        count -= 1
    return max(1, count)


def estimate(reply_text: str) -> list[WordTiming]:
    """Estimate ordered word timings from reply text. No TTS call.

    Each spoken word gets its own entry, including repeats. Offsets are
    milliseconds from estimated speech onset. Punctuation is not a word; it
    inserts a pause before the next word. Carl can later replace these
    estimates with timings from his own TTS.
    """
    tokens = _TOKEN.findall(reply_text)
    timings: list[WordTiming] = []
    cursor = 0
    previous_was_word = False
    for token in tokens:
        if token in _PAUSE_MS:
            cursor += _PAUSE_MS[token]
            previous_was_word = False
            continue
        if previous_was_word:
            cursor += _GAP_MS
        duration = max(_MIN_WORD_MS, syllables(token) * _MS_PER_SYLLABLE)
        end = cursor + duration
        timings.append(WordTiming(word=token, start_ms=cursor, end_ms=end))
        cursor = end
        previous_was_word = True
    return timings
