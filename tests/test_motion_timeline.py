import codecs
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from reelskit.motion.timeline import Part, load_sequence, sequence
from reelskit.schema import SpecError
from reelskit.standards import FRAME_RATES
from support import touch

SEQUENCES: tuple[tuple[list[Any], dict[str, float], dict[str, tuple[float, float]], float], ...] = (
    ([["title", 0.6], ["price", 0.4, {"overlap": 0.2}]], {}, {"title": (0, 0.6), "price": (0.4, 0.8)}, 0.8),
    ([["a", 2], ["b", 2, {"gap": 0.5}], ["c", 1]], {}, {"a": (0, 2), "b": (2.5, 4.5), "c": (4.5, 5.5)}, 5.5),
    ([["a", 1], ["b", 1]], {"at": 9.3}, {"a": (9.3, 10.3), "b": (10.3, 11.3)}, 11.3),
    ([["a", 1], ["b", 1]], {"at": -0.05}, {"a": (-0.05, 0.95), "b": (0.95, 1.95)}, 1.95),
    ([["a", 1, {"gap": 0.5}], ["b", 1]], {}, {"a": (0.5, 1.5), "b": (1.5, 2.5)}, 2.5),
    (
        [["a", 1], ["b", 1], ["c", 1, {"gap": 0.3}], ["d", 1, {}]],
        {"overlap": 0.1},
        {"a": (0, 1), "b": (0.9, 1.9), "c": (2.2, 3.2), "d": (3.2, 4.2)},
        4.2,
    ),
    ([["a", 1], ["b", 1]], {"gap": 0.25}, {"a": (0, 1), "b": (1.25, 2.25)}, 2.25),
    ([["a", 0.5], ["b", 0.5, {"overlap": 0.5}]], {}, {"a": (0, 0.5), "b": (0, 0.5)}, 0.5),
    ([["__proto__", 1], ["zażółć 1", 1]], {}, {"__proto__": (0, 1), "zażółć 1": (1, 2)}, 2),
    ([], {"at": 3}, {}, 3),
)
SHAPE = "of the sequence must be [name, length] or [name, length, options]"
NOT_PARTS: tuple[Any, ...] = ("b", 1, None, {}, [], ["b"], ["", 1], [1, 2], ["b", 1, {}, {}])
NOT_PARTS += tuple(["b", 1, options] for options in (None, 0.2, [0.2], "gap"))
MISTAKES: tuple[tuple[list[Any], dict[str, Any], str], ...] = (
    ([["a", 1], ["b", 1], ["a", 2]], {}, "the name a is used twice in the sequence, give every part its own"),
    *(([["a", length]], {}, "the length of a must be a number above 0") for length in (0, -1, "1", True, None)),
    ([["a", 1], ["b", 0.2, {"overlap": 0.3}]], {}, "the overlap of b is longer than the part itself"),
    ([["a", 0.2], ["b", 1, {"overlap": 0.3}]], {}, "the overlap of b is longer than the part before it"),
    ([["a", 1], ["b", 0.2]], {"overlap": 0.3}, "the overlap of b is longer than the part itself"),
    ([["a", 1, {"overlap": 0.1}]], {}, "a is the first part, so it cannot overlap another one"),
    ([["a", 1], ["b", 1, {"gap": -1}]], {}, "the gap of b must be a number of 0 or more"),
    ([["a", 1], ["b", 1, {"overlap": "1"}]], {}, "the overlap of b must be a number of 0 or more"),
    ([["a", 1]], {"gap": True}, "the gap of the sequence must be a number of 0 or more"),
    ([["a", 1]], {"at": "1"}, "at of the sequence must be a number"),
    (
        [["a", 1], ["b", 1, {"at": 3}]],
        {},
        "unknown option at of b: a part takes overlap and gap, the sequence also takes at",
    ),
    *(([["a", 1], part], {}, f"part 2 {SHAPE}") for part in NOT_PARTS),
)


class SequenceTests(unittest.TestCase):
    def test_parts_follow_each_other_with_overlaps_and_gaps(self) -> None:
        for parts, options, expected, end in SEQUENCES:
            with self.subTest(parts=parts, options=options):
                result = sequence(parts, **options)
                self.assertEqual({name: (part.start, part.end) for name, part in result.parts.items()}, expected)
                self.assertEqual([part.duration for part in result.parts.values()], [part[1] for part in parts])
                self.assertEqual(result.end, end)

    def test_one_longer_part_moves_every_later_part(self) -> None:
        short, long = (sequence([("a", length), ("b", 1, {"overlap": 0.2}), ("c", 1)]) for length in (1, 1.5))
        self.assertEqual(short.parts["a"].start, long.parts["a"].start)
        for name in ("b", "c"):
            self.assertAlmostEqual(long.parts[name].start - short.parts[name].start, 0.5)
        self.assertAlmostEqual(long.end - short.end, 0.5)

    def test_added_fractions_do_not_delay_a_part(self) -> None:
        tenths = sequence([str(number), 0.1] for number in range(90))
        self.assertEqual([part.start for part in tenths.parts.values()], [number / 10 for number in range(90)])
        for fps in FRAME_RATES:
            parts = sequence([str(number), 7 / fps] for number in range(90)).parts
            for number, part in enumerate(parts.values()):
                early = number * 7 / fps - part.start
                self.assertTrue(0 <= early < 1e-6, f"part {number} at {fps} fps starts {early} s before its frame")

    def test_every_mistake_is_explained(self) -> None:
        for parts, options, message in MISTAKES:
            with self.subTest(parts=parts, options=options), self.assertRaises(ValueError) as caught:
                sequence(parts, **options)
            self.assertEqual(str(caught.exception), message)


class TimelineFileTests(unittest.TestCase):
    def setUp(self) -> None:
        self.file = Path(self.enterContext(tempfile.TemporaryDirectory())) / "timeline.json"

    def test_parts_are_read_from_the_file(self) -> None:
        content = json.dumps({"parts": [["żółty", 1], ["b", 0.5, {"overlap": 0.25}]]}, ensure_ascii=False)
        for mark in (b"", codecs.BOM_UTF8):
            touch(self.file, mark + content.encode())
            timeline = load_sequence(self.file)
            self.assertEqual(timeline.parts, {"żółty": Part(0, 1, 1), "b": Part(0.75, 1.25, 0.5)})
            self.assertEqual(timeline.end, 1.25)

    def test_mistakes_name_the_file(self) -> None:
        for content, message in (
            ('{"parts": [["a", 0]]}', "timeline.json: the length of a must be a number above 0"),
            ('{"parts": {"a": 1}}', "timeline.json: parts must be a list"),
            ('{"part": []}', "timeline.json: unknown field part, did you mean parts?"),
            ("[]", "timeline.json: must hold a JSON object"),
            ('{"parts": [', "timeline.json: invalid JSON"),
        ):
            touch(self.file, content.encode())
            with self.subTest(content), self.assertRaises(SpecError) as caught:
                load_sequence(self.file)
            self.assertTrue(str(caught.exception).startswith(message), caught.exception)


if __name__ == "__main__":
    unittest.main()
