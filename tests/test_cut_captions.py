import json
import tempfile
import unittest
from itertools import pairwise
from pathlib import Path
from random import Random
from typing import Any

from reelskit.project import captions
from reelskit.project.cut_captions import Moved, Span, file_of, load, move, to_text
from reelskit.schema import SpecError
from support import touch

TALK = "video/talk.mp4"


def spans(*parts: tuple[float, float, float]) -> list[Span]:
    """Place parts of one recording, each with its start, its end and its speed, one after another."""
    placed: list[Span] = []
    first = 0.0
    for start, end, speed in parts:
        last = first + (end - start) / speed
        placed.append(Span(TALK, start, speed, first, last))
        first = last
    return placed


def text(start: float, end: float, shown_text: str, **fields: Any) -> dict[str, Any]:
    return {"start": start, "end": end, "text": shown_text} | fields


def spoken(start: float, end: float, *words: tuple[str, float]) -> dict[str, Any]:
    items = [{"text": word, "start": moment} for word, moment in words]
    return text(start, end, " ".join(word for word, _ in words), words=items)


def moved(items: list[dict[str, Any]], *parts: tuple[float, float, float]) -> Moved:
    return move(spans(*parts), {TALK: items})


def shown(items: list[dict[str, Any]], *parts: tuple[float, float, float]) -> list[tuple[float, float, str]]:
    return [(item["start"], item["end"], item["text"]) for item in moved(items, *parts).captions]


class MovingTests(unittest.TestCase):
    def test_times_follow_the_parts_and_their_speed(self) -> None:
        items = [text(1, 2, "one"), text(4, 5, "two"), text(8, 10, "three")]
        result = shown(items, (0.5, 2.5, 1), (4, 5, 0.5), (7, 11, 2))
        self.assertEqual(result, [(0.5, 1.5, "one"), (2, 4, "two"), (4.5, 5.5, "three")])

    def test_caption_in_a_part_that_was_taken_out_is_gone(self) -> None:
        self.assertEqual(shown([text(1, 2, "one"), text(3, 4, "two")], (0, 1, 1), (3, 5, 1)), [(1, 2, "two")])

    def test_caption_goes_on_after_a_pause_was_taken_out(self) -> None:
        result = moved([text(1, 4, "one two")], (0, 2, 1), (2.5, 6, 1))
        self.assertEqual(result.captions, [text(1, 3.5, "one two")])
        self.assertEqual(result.unsure, {TALK: [1]})

    def test_repeated_or_turned_parts_repeat_their_captions(self) -> None:
        items = [text(0.5, 1.5, "one"), text(2, 3, "two")]
        self.assertEqual(shown(items, (0, 1.5, 1), (0.5, 1.5, 1)), [(0.5, 1.5, "one"), (1.5, 2.5, "one")])
        self.assertEqual(shown(items, (2, 3, 1), (0, 2, 1)), [(0, 1, "two"), (1.5, 2.5, "one")])

    def test_rest_too_short_to_read_is_dropped_but_a_short_caption_stays(self) -> None:
        items = [text(0, 1, "one"), text(1, 1.2, "two"), text(1.2, 3, "three")]
        self.assertEqual(shown(items, (0.8, 1.45, 1)), [(0.2, 0.4, "two")])

    def test_words_decide_what_stays_of_a_caption(self) -> None:
        items = [spoken(1, 4, ("One", 1), ("um", 2), ("two", 3)) | {"text": "One um\ntwo", "voice": "Ola"}]
        result = moved(items, (0, 2, 1), (2.9, 5, 1))
        words = [{"text": "One", "start": 1}, {"text": "two", "start": 2.1}]
        self.assertEqual(result.captions, [text(1, 3.1, "One\ntwo", words=words, voice="Ola")])
        self.assertEqual(result.unsure, {})
        self.assertEqual(shown(items, (0, 2.5, 1)), [(1, 2.5, "One um")])
        self.assertEqual(shown(items, (2.9, 5, 1)), [(0, 1.1, "two")])
        self.assertEqual(shown(items, (3.3, 5, 1)), [])

    def test_word_that_starts_a_moment_before_the_part_is_heard(self) -> None:
        items = [spoken(1, 3, ("One", 1), ("two", 1.97))]
        result = moved(items, (2, 3, 1)).captions[0]
        self.assertEqual((result["text"], result["words"][0]["start"]), ("two", 0))
        self.assertEqual(shown(items, (0, 2, 1)), [(1, 2, "One")])

    def test_word_without_a_space_and_the_end_of_a_word_are_kept(self) -> None:
        words = [
            {"text": word, "start": moment, "end": moment + 0.5} for word, moment in (("字", 1), ("幕", 2), ("だ", 3))
        ]
        result = moved([text(1, 4, "字幕だ", words=words)], (0, 4, 2)).captions
        self.assertEqual(result[0]["words"][1], {"text": "幕", "start": 1, "end": 1.25})
        self.assertEqual(shown([text(1, 4, "字幕だ", words=words)], (1.5, 4, 1))[0][2], "幕だ")

    def test_recordings_do_not_share_captions(self) -> None:
        parts = [Span("a.mp4", 0, 1, 0, 2), Span("b.mp4", 0, 1, 2, 4), Span("c.mp4", 0, 1, 4, 6)]
        result = move(parts, {"a.mp4": [text(0, 2, "one")], "b.mp4": [text(0, 2, "two")]})
        self.assertEqual([(item["start"], item["text"]) for item in result.captions], [(0, "one"), (2, "two")])

    def test_result_is_always_a_valid_caption_file(self) -> None:
        for seed in range(150):
            random = Random(seed)
            items, start = [], 0.0
            for number in range(random.randint(1, 12)):
                start += random.choice((0, random.uniform(0, 1)))
                times = sorted(random.uniform(0, 0.9) for _ in range(random.randint(2, 4)))
                length = random.uniform(1, 3)
                spots = [(f"w{number}{place}", start + time * length) for place, time in enumerate(times)]
                spots[0] = (spots[0][0], start)
                items.append(spoken(start, start + length, *spots))
                start += length
            parts = []
            for _ in range(random.randint(1, 6)):
                first = random.uniform(0, start)
                parts.append((first, first + random.uniform(0.1, 4), random.choice((0.25, 0.7, 1, 1.3, 4))))
            with self.subTest(seed=seed):
                self.assert_valid(moved(items, *parts).captions, spans(*parts)[-1].last)

    def assert_valid(self, items: list[dict[str, Any]], length: float) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = touch(Path(folder) / "captions.json", to_text(items).encode())
            read = captions.load(path)
        self.assertEqual(captions.text_problems(read) + captions.timing_problems(read, length), [])
        self.assertTrue(all(earlier.end <= later.start for earlier, later in pairwise(read)))


class ReadingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_captions_lie_next_to_the_recording(self) -> None:
        recording = self.folder / "rozmowa 1.mp4"
        self.assertIsNone(file_of(recording))
        srt = touch(self.folder / "rozmowa 1.srt")
        self.assertEqual(file_of(recording), srt)
        own = touch(self.folder / "rozmowa 1.captions.json")
        self.assertEqual(file_of(recording), own)

    def test_every_type_of_captions_is_read(self) -> None:
        srt = touch(self.folder / "a.srt", "1\n00:00:01,000 --> 00:00:02,000\nZażółć\n".encode("cp1250"))
        self.assertEqual(load(srt), [text(1, 2, "Zażółć", words=[])])
        vtt = touch(self.folder / "a.vtt", b"WEBVTT\n\n00:01.000 --> 00:02.000\nOne <00:01.500>two\n")
        self.assertEqual([word["start"] for word in load(vtt)[0]["words"]], [1, 1.5])
        items = [text(1, 2, "one", voice="Ola")]
        self.assertEqual(load(touch(self.folder / "a.captions.json", to_text(items).encode())), items)
        self.assertEqual(
            json.loads(to_text(moved(load(srt), (0, 3, 1)).captions)), {"captions": [text(1, 2, "Zażółć")]}
        )

    def test_broken_captions_are_named_with_their_file(self) -> None:
        srt = b"1\n00:00:01,000 --> 00:00:03,000\nOne\n\n2\n00:00:02,000 --> 00:00:04,000\nTwo\n"
        with self.assertRaises(SpecError) as caught:
            load(touch(self.folder / "a.srt", srt))
        expected = "a.srt: caption 2 (0:02.000 to 0:04.000): overlaps caption 1, 0:03.000 is its end"
        self.assertEqual(caught.exception.problems, [expected])
        with self.assertRaisesRegex(SpecError, "a.vtt: line 1: a WebVTT file must start with WEBVTT"):
            load(touch(self.folder / "a.vtt", b"x"))


if __name__ == "__main__":
    unittest.main()
