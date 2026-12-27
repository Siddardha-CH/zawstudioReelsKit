"""Takes the pauses out of a recording. The ``whisper`` filter of ffmpeg would stretch words over them."""

from __future__ import annotations

from array import array
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from math import sqrt, sumprod

from reelskit.sound.words import SpokenWord
from reelskit.standards import MIN_SILENCE_S

STEP_S = 0.02
PAUSE_BELOW_DB = 14.0
EDGE_S = 0.06
GAP_S = 0.2


@dataclass(frozen=True, slots=True)
class Part:
    """Speech between two pauses. It is at second ``start`` of the recording and ``place`` of the shorter sound."""

    start: float
    end: float
    place: float

    def recorded(self, second: float) -> float:
        """Return the second of the recording, never one outside this part."""
        return min(max(self.start + second - self.place, self.start), self.end)


def _spans(peaks: Sequence[float], limit: float) -> list[tuple[int, int]]:
    """Return the first step and the step after the last one of everything louder than a limit."""
    spans: list[tuple[int, int]] = []
    for step in (number for number, peak in enumerate(peaks) if peak > limit):
        if spans and (step - spans[-1][1]) * STEP_S < MIN_SILENCE_S:
            spans[-1] = spans[-1][0], step + 1
        else:
            spans.append((step, step + 1))
    return spans


def without_pauses(samples: bytes, rate: int) -> tuple[bytes, list[Part]]:
    """Return mono floats with short gaps instead of pauses, and the parts that they consist of.

    The limit depends on the average level, so a quiet recording gives the same parts as a loud one. When the noise
    of a room is louder than the limit, the whole recording is one part.
    """
    sound, size = array("f", samples), round(STEP_S * rate)
    steps = [sound[first : first + size] for first in range(0, len(sound), size)]
    limit = sqrt(sumprod(sound, sound) / max(len(sound), 1)) * 10 ** (-PAUSE_BELOW_DB / 20)
    joined, parts, edge = array("f"), list[Part](), round(EDGE_S * rate)
    for first, after in _spans([max(max(step), -min(step)) for step in steps], limit):
        if parts:
            joined.extend([0.0] * round(GAP_S * rate))
        start, end = max(first * size - edge, 0), min(after * size + edge, len(sound))
        parts.append(Part(start / rate, end / rate, len(joined) / rate))
        joined.extend(sound[start:end])
    return joined.tobytes(), parts


def recorded_words(words: Iterable[SpokenWord], parts: Sequence[Part]) -> list[SpokenWord]:
    """Give words of the shorter sound their times in the recording. A word belongs to the part with its middle."""
    result = []
    for word in words:
        middle = (word.start + word.end) / 2
        part = max((part for part in parts if part.place <= middle), key=lambda part: part.place, default=parts[0])
        result.append(SpokenWord(word.text, part.recorded(word.start), part.recorded(word.end)))
    return result
