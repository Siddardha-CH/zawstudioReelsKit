"""The words of a recording with their times, which every way of speech recognition returns."""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass

SHORTEST_WORD_S = 0.01
TIME_DIGITS = 3


@dataclass(frozen=True, slots=True)
class SpokenWord:
    """A word with its punctuation. ``start`` and ``end`` are seconds of the recording."""

    text: str
    start: float
    end: float


def unknown_language(language: str | None) -> ValueError:
    return ValueError(f"the speech model does not know the language '{language}'")


def in_order(words: Iterable[SpokenWord]) -> list[SpokenWord]:
    """Give every word a time of its own. The times of a model can overlap, run backwards or have no length."""
    found = [word for word in words if word.text]
    if not found:
        return []
    starts: list[float] = []
    for word in found:
        earliest = starts[-1] + SHORTEST_WORD_S if starts else 0.0
        starts.append(round(max(word.start, earliest), TIME_DIGITS))
    result = []
    for word, start, following in zip(found, starts, [*starts[1:], math.inf], strict=True):
        end = round(max(word.end, start + SHORTEST_WORD_S), TIME_DIGITS)
        result.append(SpokenWord(word.text, start, min(end, following)))
    return result
