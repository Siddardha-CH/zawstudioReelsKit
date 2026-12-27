"""Builds captions with word times from the words of a recording."""

from __future__ import annotations

import math
from collections.abc import Iterator, Sequence
from pathlib import Path

from reelskit.delivery import settings
from reelskit.film.spec import Audio
from reelskit.project.captions import Caption, Word
from reelskit.schema import build, read_object
from reelskit.sound.words import TIME_DIGITS, SpokenWord
from reelskit.standards import MIN_SILENCE_S, SPOKEN_CAPTION_LENGTH, SPOKEN_CAPTION_WORDS

SOUND_FIELDS = ("voice", "audio", "music")
SENTENCE_ENDS = (".", "!", "?", "\u2026")
CLOSING_MARKS = "\"')\u201d\u2019\u00bb"


def start_second(project_dir: Path, recording: Path) -> float:
    """Return the second of a recording that plays when the film starts. Only a text film names it."""
    path = settings.engine_file(project_dir)
    film = read_object(path) if path is not None and path.name == "film.json" else {}
    for field in filter(film.get, SOUND_FIELDS):
        audio = build(Audio, film[field], f"film.json: {field}")
        if Path(audio.file).resolve() == recording.resolve():
            return audio.start_s
    return 0.0


def _in_film(words: Sequence[SpokenWord], start_s: float, film_s: float) -> Iterator[SpokenWord]:
    """Give the words the times of the film. A word that the film cuts off is as long as it can be heard."""
    for word in words:
        start, end = (round(second - start_s, TIME_DIGITS) for second in (word.start, word.end))
        if end > 0:
            yield SpokenWord(word.text, max(start, 0.0), min(end, film_s) if start < film_s else end)


def _phrases(words: Sequence[SpokenWord]) -> Iterator[list[SpokenWord]]:
    """Split the words after every sentence and at every pause."""
    phrase: list[SpokenWord] = []
    for word in words:
        if phrase:
            is_end = phrase[-1].text.rstrip(CLOSING_MARKS).endswith(SENTENCE_ENDS)
            if is_end or word.start - phrase[-1].end >= MIN_SILENCE_S:
                yield phrase
                phrase = []
        phrase.append(word)
    if phrase:
        yield phrase


def _text(words: Sequence[SpokenWord]) -> str:
    return " ".join(word.text for word in words)


def _packed(phrase: Sequence[SpokenWord], width: int) -> list[list[SpokenWord]]:
    blocks: list[list[SpokenWord]] = [[]]
    for word in phrase:
        block = blocks[-1]
        if block and (len(block) == SPOKEN_CAPTION_WORDS or len(_text([*block, word])) > width):
            blocks.append([])
        blocks[-1].append(word)
    return blocks


def _blocks(phrase: list[SpokenWord]) -> list[list[SpokenWord]]:
    """Keep a short sentence whole. Split a longer one into as few blocks as possible, about equally wide."""
    if len(_text(phrase)) <= SPOKEN_CAPTION_LENGTH:
        return [phrase]
    fewest = len(_packed(phrase, SPOKEN_CAPTION_LENGTH))
    choices = (_packed(phrase, width) for width in range(1, SPOKEN_CAPTION_LENGTH + 1))
    return next(blocks for blocks in choices if len(blocks) == fewest)


def from_words(words: Sequence[SpokenWord], start_s: float = 0.0, film_s: float | None = None) -> list[Caption]:
    """Return the captions of a film that starts at second ``start_s`` of the recording.

    A caption stays until the next one, but not longer than a pause after its last word.
    """
    end_of_film = math.inf if film_s is None else film_s
    spoken = list(_in_film(words, start_s, end_of_film))
    blocks = [block for phrase in _phrases(spoken) for block in _blocks(phrase)]
    if not blocks:
        return []
    limits = [*(block[0].start for block in blocks[1:]), end_of_film]
    captions = []
    for block, limit in zip(blocks, limits, strict=True):
        last = block[-1].end
        end = max(last, min(round(last + MIN_SILENCE_S, TIME_DIGITS), limit))
        times = tuple(Word(word.text, word.start, word.end) for word in block)
        captions.append(Caption(block[0].start, end, _text(block), times))
    return captions
