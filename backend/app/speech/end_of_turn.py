import array
import math
import sys


class EndOfTurn:
    """Backend-owned pause detection for automatic voice turns.

    Push-to-talk does not commit from silence. Automatic mode commits after
    speech has been heard and then a configurable run of quiet samples.
    A second commit is ignored so a pause and an explicit release cannot
    submit the same utterance twice.
    """

    def __init__(self, pause_ms: int, sample_rate: int = 16000, rms_threshold: int = 250) -> None:
        self.pause_samples = max(1, int(sample_rate * pause_ms / 1000))
        self.rms_threshold = rms_threshold
        self.speech_seen = False
        self.silence_samples = 0
        self.committed = False

    def feed(self, pcm: bytes) -> bool:
        """Return True once, when automatic mode should commit."""
        if self.committed or len(pcm) < 2:
            return False
        samples = _samples(pcm)
        if not samples:
            return False
        if _rms(samples) >= self.rms_threshold:
            self.speech_seen = True
            self.silence_samples = 0
            return False
        if not self.speech_seen:
            return False
        self.silence_samples += len(samples)
        return self.silence_samples >= self.pause_samples

    def mark_committed(self) -> None:
        self.committed = True


def _samples(pcm: bytes) -> array.array:
    usable = pcm[: len(pcm) - (len(pcm) % 2)]
    samples = array.array("h")
    samples.frombytes(usable)
    if sys.byteorder != "little":
        samples.byteswap()
    return samples


def _rms(samples: array.array) -> float:
    total = 0
    for sample in samples:
        total += sample * sample
    return math.sqrt(total / len(samples))
