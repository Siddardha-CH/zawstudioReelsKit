import contextlib
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from reelskit.delivery.cut_clip import MARK
from reelskit.delivery.cut_freshness import list_mark, notes
from reelskit.project.cut_list import clip_of, load, path_of
from support import touch

PART = {"file": "video/talk.mp4", "from": 0.5, "to": 2}


class CutFreshnessTests(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(contextlib.chdir(self.enterContext(tempfile.TemporaryDirectory())))
        self.which = self.enterContext(mock.patch("shutil.which", return_value="ffprobe"))
        self.project = Path("work", "projects", "launch")
        touch(clip_of(self.project))
        self.old = self.mark(PART, PART | {"from": 1})

    def mark(self, *parts: dict[str, Any]) -> str:
        touch(path_of(self.project), json.dumps({"cuts": parts}).encode())
        return list_mark(load(self.project))

    def found(self, **tags: str) -> list[str]:
        saved = {"comment": MARK, "description": self.old} | tags
        with mock.patch("reelskit.delivery.cut_freshness.file_tags", return_value=saved):
            return notes(self.project)

    def test_what_changes_the_clip_changes_the_mark(self) -> None:
        self.assertRegex(self.old, "^cut list [0-9a-f]{64}$")
        second = PART | {"from": 1}
        for parts in (
            [PART],
            [second, PART],
            [PART, second | {"file": "video/other.mp4"}],
            [PART, second | {"from": 1.1}],
            [PART, second | {"to": 2.1}],
            [PART, second | {"speed": 2}],
        ):
            with self.subTest(parts):
                self.assertNotEqual(self.mark(*parts), self.old)

    def test_notes_and_spelling_do_not_change_the_mark(self) -> None:
        same = {"to": 2.0, "note": "second take", "speed": 1.0, "file": "video\\talk.mp4", "from": 0.50}
        self.assertEqual(self.mark(same, PART | {"from": 1.0, "speed": 1}), self.old)

    def test_clip_of_another_list_is_named_with_the_command(self) -> None:
        self.assertEqual(self.found(), [])
        self.assertEqual(self.found(description=list_mark(load(self.project), zoom=True)), [])
        self.mark(PART)
        text = "cut-01.mp4 was made from an older cuts.json: run `reels cut {}`"
        self.assertEqual(self.found(), [text.format("work/projects/launch")])
        self.assertEqual(
            self.found(description=f"{self.old} with zoom"), [text.format("work/projects/launch --zoom-cuts")]
        )
        self.project = self.project.rename(self.project.with_name("my film"))
        self.assertEqual(self.found(), [text.format('"work/projects/my film"')])

    def test_nothing_is_said_when_there_is_nothing_to_compare(self) -> None:
        self.mark(PART)
        for tags in ({"description": ""}, {"description": "Our holiday"}, {"comment": "saved by another program"}):
            with self.subTest(tags):
                self.assertEqual(self.found(**tags), [])
        self.which.return_value = None
        self.assertEqual(self.found(), [])
        self.which.return_value = "ffprobe"
        touch(path_of(self.project), b'{"cuts": [')
        self.assertEqual(self.found(), [])
        path_of(self.project).unlink()
        self.assertEqual(self.found(), [])
        self.mark(PART)
        clip_of(self.project).unlink()
        self.assertEqual(self.found(), [])


if __name__ == "__main__":
    unittest.main()
