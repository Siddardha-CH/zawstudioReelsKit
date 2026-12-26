import tempfile
import unittest
from pathlib import Path

from reelskit.delivery.loop_preview import MARK, is_loop_preview, loop_preview_file
from support import touch

PREVIEW = b"ftyp moov " + MARK.encode()


class LoopPreviewTests(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_films_with_the_same_name_and_another_format_have_a_preview_each(self) -> None:
        for film, preview in (
            ("x.mp4", "x.loop.mp4"),
            ("x.mov", "x.mov.loop.mp4"),
            ("x.webm", "x.webm.loop.mp4"),
            ("Zażółć 1.5.mp4", "Zażółć 1.5.loop.mp4"),
        ):
            self.assertEqual(loop_preview_file(self.folder / film), self.folder / preview)

    def test_only_an_earlier_preview_is_replaced(self) -> None:
        file = touch(self.folder / "x.loop.mp4", PREVIEW)
        self.assertEqual(loop_preview_file(self.folder / "x.mp4"), file)
        touch(file, b"my own film")
        with self.assertRaisesRegex(FileExistsError, r"x\.loop\.mp4 is not a preview from `reels loop`.* --out "):
            loop_preview_file(self.folder / "x.mp4")

    def test_preview_is_known_by_its_name_and_its_mark(self) -> None:
        for name, content, expected in (
            ("x.loop.mp4", PREVIEW, True),
            ("X.LOOP.MP4", PREVIEW, True),
            ("y.loop.mp4", b"my own film", False),
            ("clip.mp4", PREVIEW, False),
        ):
            with self.subTest(name=name, content=content):
                self.assertEqual(is_loop_preview(touch(self.folder / name, content)), expected)

    def test_missing_file_and_folder_are_not_a_preview(self) -> None:
        folder = self.folder / "folder.loop.mp4"
        self.assertFalse(is_loop_preview(folder))
        folder.mkdir()
        self.assertFalse(is_loop_preview(folder))


if __name__ == "__main__":
    unittest.main()
