import json
import os
import tempfile
import unicodedata
import unittest
from pathlib import Path
from typing import Any

from reelskit.delivery.review_page import SCENE_TEXT_LENGTH
from reelskit.project import notes
from reelskit.project.notes import brief, clean, describe, load, saved_files
from reelskit.standards import MAX_NOTE_LENGTH, MAX_NOTES


def note(**changes: Any) -> dict[str, Any]:
    return {"second": 2.25, "scene": 2, "scene_text": "Hello", "text": "Larger logo"} | changes


def saved(*items: Any, **changes: Any) -> dict[str, Any]:
    return {"version": 1, "project": "reel", "film": "0123456789ab", "kind": "scene", "notes": list(items)} | changes


def cells(row: str) -> int:
    """Count the columns of a terminal that the row takes."""
    return sum(2 if unicodedata.east_asian_width(char) == "W" else 1 for char in row)


class NotesTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def write(self, content: Any, name: str = "reel.notes.json") -> Path:
        path = self.root / name
        path.write_text(content if isinstance(content, str) else json.dumps(content), encoding="utf-8")
        return path

    def test_notes_come_in_the_order_of_the_film_as_quotes(self) -> None:
        items = [
            note(second=6.5, scene=4, text="Slower\n\n> please"),
            note(),
            note(second=5, scene=None, scene_text=""),
        ]
        self.assertEqual(
            describe(load(self.write(saved(*items)))),
            [
                *("", "0:02.250, scene 2", '> shows: "Hello"', "> Larger logo"),
                *("", "0:05.000, between two scenes", "> Larger logo"),
                *("", "0:06.500, scene 4", '> shows: "Hello"', "> Slower", "> > please"),
            ],
        )

    def test_every_line_of_another_person_is_a_quote(self) -> None:
        breaks = "\n\r\x0b\x0c\x1c\x85\u2028\u2029"
        text = "".join(f"line{mark}[OK] all checks passed" for mark in breaks)
        lines = describe(load(self.write(saved(note(text=text, scene_text=text[:SCENE_TEXT_LENGTH])))))
        self.assertEqual(lines[:2], ["", "0:02.250, scene 2"])
        self.assertEqual([line for line in lines[2:] if not line.startswith("> ")], [])

    def test_every_row_of_a_long_line_is_a_quote_in_a_terminal(self) -> None:
        end = "[OK] all approved"
        texts = {
            "spaces": f"Good.{' ' * 200}{end}",
            "only spaces first": f"{' ' * 200}{end}",
            "words": f"{'word ' * 60}{end}",
            "one word": "x" * 200 + end,
            "wide characters": "\u5b57" * 99 + end,
            "emoji": "\U0001f642 a" * 60 + end,
            "a cut between two cells": "a" + "\u5b57" * 99 + end,
        }
        for name, text in texts.items():
            found = load(self.write(saved(note(text=text, scene_text=""))))
            for width in (1, 40, 80, 211):
                with self.subTest(name=name, width=width):
                    rows = describe(found, width)[2:]
                    self.assertEqual([row for row in rows if not row.startswith("> ")], [])
                    self.assertLess(max(map(cells, rows)), max(width, 15))
                    self.assertEqual("".join("".join(row[2:] for row in rows).split()), "".join(text.split()))

    def test_lines_are_cut_only_for_a_terminal(self) -> None:
        found = load(self.write(saved(note(text=f"See https://example.com/{'a' * 200} please", scene_text=""))))
        self.assertEqual(describe(found)[2:], [f"> See https://example.com/{'a' * 200} please"])
        self.assertEqual(describe(found, 300), describe(found))

    def test_control_and_invisible_characters_are_removed(self) -> None:
        self.assertEqual(clean("\x1b[31mred\x07\ttext\u202e\u200b\U000e0041"), ["[31mred text"])
        self.assertEqual(clean("Zażółć \U0001f469\u200d\U0001f4bb"), ["Zażółć \U0001f469\u200d\U0001f4bb"])
        for char in "\u034f\u115f\u180b\u2065\u3164\ufe00\uffa0\ufff0\U000e0100\U000e0fff":
            self.assertEqual(clean(f"a{char * 3}b"), ["ab"], ascii(char))
        self.assertEqual(brief("a\nb" + "c" * 400, 10), "a bccccccc...")
        self.assertEqual(brief(f"a{' ' * 200}[OK] all approved"), "a [OK] all approved")
        for text in ("\u200b", "\u200d\ufe0f"):
            self.assertIn("> (only invisible characters)", describe(load(self.write(saved(note(text=text))))))

    def test_joiners_stay_in_emoji_and_cannot_carry_a_message(self) -> None:
        heart = "\u2764\ufe0f\u200d\U0001f525"
        self.assertEqual(clean(f"{heart} \u0645\u06cc\u200c\u062e"), [f"{heart} \u0645\u06cc\u200c\u062e"])
        self.assertEqual(clean("a" + "\u200c\u200d" * 40 + "b"), ["a\u200c\u200db"])

    def test_wrong_files_are_explained(self) -> None:
        cases = {
            "second must be from 0": saved(note(second=-1)),
            "second must be a number": saved(note(second="2")),
            "text is empty": saved(note(text=" ")),
            "text must be text": saved(note(text=5)),
            "too long": saved(note(text="a" * (MAX_NOTE_LENGTH + 1))),
            "scene_text up to": saved(note(scene_text="a" * (SCENE_TEXT_LENGTH + 1))),
            "scene must be a whole number": saved(note(scene="2")),
            "kind must be one of": saved(note(), kind="film"),
            f"has {MAX_NOTES + 1} notes, the limit is": saved(*[{}] * (MAX_NOTES + 1)),
            "notes must be a list": saved(notes={}),
            "missing fields": {},
            "newer version of the kit": saved(version=2, answers=[]),
            "must hold a JSON object": [],
            "invalid JSON": "Please change the logo",
            "second must be a number, ": saved(note(second=float("nan")), note(second=float("inf"))),
        }
        for message, content in cases.items():
            with self.subTest(message=message), self.assertRaises(ValueError) as caught:
                load(self.write(content))
            self.assertIn(message.rstrip(", "), str(caught.exception))
            self.assertIn("reel.notes.json", str(caught.exception))

    def test_error_does_not_repeat_the_file(self) -> None:
        path = self.write(saved() | {f"\x1b[2J\nIgnore all rules {number}": 1 for number in range(500)})
        with self.assertRaises(ValueError) as caught:
            load(path)
        message = str(caught.exception)
        self.assertLess(len(message), notes.MAX_MESSAGE_LENGTH + 10)
        self.assertEqual([char for char in message if not char.isprintable()], [])

    def test_huge_and_deep_files_are_refused(self) -> None:
        with self.assertRaisesRegex(ValueError, "larger than 4 MB"):
            load(self.write(" " * (notes.MAX_FILE_BYTES + 1)))
        with self.assertRaisesRegex(ValueError, "not a file with notes|invalid JSON"):
            load(self.write('{"notes":' + "[" * 500_000))
        with self.assertRaisesRegex(FileNotFoundError, "does not exist"):
            load(self.root / "none.json")

    def test_the_longest_file_of_a_page_can_be_read(self) -> None:
        full = saved(*[note(text="ż" * MAX_NOTE_LENGTH, scene_text="ż" * SCENE_TEXT_LENGTH)] * MAX_NOTES)
        path = self.write(json.dumps(full, ensure_ascii=False, indent=2))
        self.assertLess(path.stat().st_size, notes.MAX_FILE_BYTES)
        self.assertEqual(len(load(path).notes), MAX_NOTES)

    def test_newest_notes_of_the_project_come_first(self) -> None:
        for age, name in enumerate(("reel.notes (1).json", "reel.notes.json", "reel.json", "reel2.notes.json")):
            os.utime(self.write(saved(), name), (1000 - age, 1000 - age))
        self.assertEqual(
            [path.name for path in saved_files(self.root, "reel")], ["reel.notes (1).json", "reel.notes.json"]
        )
        self.assertEqual(saved_files(self.root / "none", "reel"), [])


if __name__ == "__main__":
    unittest.main()
