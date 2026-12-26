import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from reelskit.cli.app import main
from support import touch


class LoopCommandTests(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(contextlib.chdir(self.enterContext(tempfile.TemporaryDirectory())))
        self.errors = self.enterContext(contextlib.redirect_stderr(io.StringIO()))

    def test_project_without_a_film_says_how_to_get_one(self) -> None:
        project, film = Path("work", "projects", "reel"), Path("work", "projects", "reel", "out", "reel.mp4")
        project.mkdir(parents=True)
        self.assertEqual(main(["loop", str(project)]), 2)
        self.assertIn(f"[FAIL] there is no {film}, run `reels render {project}` first", self.errors.getvalue())

    def test_project_in_the_current_folder_keeps_its_name(self) -> None:
        Path("reel").mkdir()
        self.enterContext(contextlib.chdir("reel"))
        self.assertEqual(main(["loop", "."]), 2)
        self.assertIn(f"there is no {Path('out', 'reel.mp4')}, run", self.errors.getvalue())

    def test_preview_must_be_an_mp4_file(self) -> None:
        touch(Path("film.mp4"))
        self.assertEqual(main(["loop", "film.mp4", "--out", "join.gif"]), 2)
        self.assertIn("--out must end with .mp4", self.errors.getvalue())
        self.assertFalse(Path("join.gif").exists())

    def test_own_film_with_the_name_of_the_preview_is_kept(self) -> None:
        touch(Path("film.mp4"))
        own = touch(Path("film.loop.mp4"), b"my own film")
        self.assertEqual(main(["loop", "film.mp4"]), 2)
        self.assertIn("[FAIL] film.loop.mp4 is not a preview from `reels loop`, so it is not", self.errors.getvalue())
        self.assertIn("reels loop film.mp4 --out <file>.mp4", self.errors.getvalue())
        self.assertEqual(own.read_bytes(), b"my own film")

    def test_file_that_is_not_a_film_leaves_no_preview(self) -> None:
        touch(Path("film.mp4"))
        self.assertEqual(main(["loop", "film.mp4"]), 2)
        self.assertRegex(self.errors.getvalue(), r"\[FAIL\] (cannot check film\.mp4: |ffmpeg)")
        self.assertEqual([file.name for file in Path().iterdir()], ["film.mp4"])


if __name__ == "__main__":
    unittest.main()
