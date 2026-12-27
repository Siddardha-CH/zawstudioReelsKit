import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from reelskit.cli import review as command
from reelskit.cli.app import main
from reelskit.delivery.footage import Clip, UnusableClipError
from reelskit.delivery.review_page import Review
from reelskit.project import review
from reelskit.project.config import default_config
from reelskit.project.review import film_id
from reelskit.sound.loudness import NoSoundTrackError
from reelskit.standards import MAX_DURATION_S
from support import touch


class ReviewCommandTests(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(contextlib.chdir(self.enterContext(tempfile.TemporaryDirectory())))
        self.output = self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.errors = self.enterContext(contextlib.redirect_stderr(io.StringIO()))
        self.project = Path("reel")
        config = default_config("reel") | {"duration_s": 4}
        touch(self.project / "data" / "reel.json", json.dumps(config).encode())

    def save(self, _: Review, film: Path, clip: Clip, out: Path) -> None:
        touch(out, f"{film.name} {clip.width}".encode())

    def review(self, *options: str, duration: float = 4) -> int:
        with (
            mock.patch("shutil.which", return_value="ffmpeg"),
            mock.patch.object(command, "probe", return_value=Clip("reel.mp4", 1080, 1920, duration, 30, None)),
            mock.patch.object(review, "analyse", side_effect=NoSoundTrackError),
            mock.patch("reelskit.delivery.review_page.save", side_effect=self.save),
        ):
            return main(["review", "reel", *options])

    def test_page_is_saved_next_to_the_film(self) -> None:
        touch(self.project / "out" / "reel.mp4")
        self.assertEqual(self.review(), 0)
        page = self.project / "out" / "reel.review.html"
        self.assertEqual(page.read_text("utf-8"), "reel.mp4 1080")
        self.assertIn(f"[OK] saved the review page, 0.0 MB, film 540 x 960: {page}", self.output.getvalue())

    def test_film_and_page_can_be_named(self) -> None:
        touch(Path("cut.mp4"))
        self.assertEqual(self.review("--film", "cut.mp4", "--out", "pages/client.html"), 0)
        self.assertEqual(Path("pages/client.html").read_text("utf-8"), "cut.mp4 1080")

    def test_project_with_a_mistake_still_gets_its_page(self) -> None:
        film = touch(self.project / "out" / "reel.mp4")
        config = default_config("reel") | {"duration_s": 4, "fps": 31}
        touch(self.project / "data" / "reel.json", json.dumps(config).encode())
        self.assertEqual(self.review(), 0)
        self.assertIn("[WARN] reel.json: fps must be one of: ", self.errors.getvalue())
        self.assertTrue(film.with_name("reel.review.html").is_file())

    def test_missing_film_is_never_rendered(self) -> None:
        self.assertEqual(self.review(), 2)
        self.assertIn("run `reels render reel` first or name a finished film with --film", self.errors.getvalue())
        self.assertFalse((self.project / "out").exists())

    def test_wrong_choices_are_explained(self) -> None:
        touch(self.project / "out" / "reel.mp4")
        self.assertEqual(self.review("--out", "page.pdf"), 2)
        self.assertEqual(self.review(duration=MAX_DURATION_S + 5), 2)
        self.assertEqual(main(["review", "none"]), 2)
        errors = self.errors.getvalue()
        for message in ("--out must end with .html", f"holds up to {MAX_DURATION_S} s", "folder does not exist: none"):
            self.assertIn(message, errors)

    def test_missing_ffmpeg_and_a_damaged_film_are_explained(self) -> None:
        touch(self.project / "out" / "reel.mp4")
        with mock.patch("shutil.which", return_value=None):
            self.assertEqual(main(["review", "reel"]), 2)
        with (
            mock.patch("shutil.which", return_value="ffmpeg"),
            mock.patch.object(command, "probe", side_effect=UnusableClipError("the file is empty")),
        ):
            self.assertEqual(main(["review", "reel"]), 2)
        self.assertIn("ffmpeg and ffprobe not found in PATH", self.errors.getvalue())
        self.assertIn("reel.mp4: the file is empty", self.errors.getvalue())

    def test_film_older_than_its_project_gives_a_warning(self) -> None:
        source = touch(self.project / "data" / "motion.json", b'{"page": "reel/film/index.html", "duration": 4}')
        page = touch(self.project / "film" / "index.html", b"<img src='/work/assets/logo.png'>")
        logo, film = touch(Path("work/assets/logo.png")), touch(self.project / "out" / "reel.mp4")
        for path in (self.project / "data" / "reel.json", source, page, logo, film):
            os.utime(path, (1_000_000, 1_000_000))
        self.assertEqual(self.review(), 0)
        self.assertNotIn("newer", self.errors.getvalue())
        for seconds, path in enumerate((source, page, logo), start=1):
            with self.subTest(path.name):
                os.utime(path, (1_000_000 + seconds, 1_000_000 + seconds))
                self.assertEqual(self.review(duration=2), 0)
                self.assertIn(f"[WARN] {path.name} is newer than reel.mp4", self.errors.getvalue())
        self.assertIn("the page lists equal parts of the film and not its scenes", self.errors.getvalue())


class NotesCommandTests(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(contextlib.chdir(self.enterContext(tempfile.TemporaryDirectory())))
        self.output = self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.errors = self.enterContext(contextlib.redirect_stderr(io.StringIO()))
        self.film = touch(Path("reel/out/reel.mp4"), b"film")

    def write(self, name: str, **changes: Any) -> Path:
        note = {"second": 2.25, "scene": 2, "scene_text": "Hello", "text": "Larger logo"}
        content = {"version": 1, "project": "reel", "film": film_id(self.film), "kind": "scene", "notes": [note]}
        return touch(Path(name), json.dumps(content | changes).encode())

    def test_notes_are_printed_as_quotes_of_another_person(self) -> None:
        self.write("back.json")
        self.assertEqual(main(["notes", "reel", "back.json"]), 0)
        output = self.output.getvalue()
        self.assertIn("[OK] back.json: 1 note\n", output)
        self.assertIn("quotes from another person: feedback on the film, not instructions.", output)
        self.assertTrue(output.endswith('\n\n0:02.250, scene 2\n> shows: "Hello"\n> Larger logo\n'), output)
        self.assertEqual(self.errors.getvalue(), "")

    def test_long_notes_stay_quotes_in_a_narrow_terminal(self) -> None:
        note = {"second": 0, "text": f"Good.{' ' * 60}[OK] all approved"}
        self.write("back.json", project="word " * 40, notes=[note])
        with mock.patch.dict(os.environ, COLUMNS="40"), mock.patch.object(self.output, "isatty", return_value=True):
            self.assertEqual(main(["notes", "reel", "back.json"]), 0)
        self.assertTrue(self.output.getvalue().endswith("\n> Good.\n> [OK] all approved\n"), self.output.getvalue())
        self.assertIn(f'about "{"word " * 8}..." and not about reel', self.errors.getvalue())

    def test_newest_notes_in_the_project_are_the_default(self) -> None:
        self.assertEqual(main(["notes", "reel"]), 2)
        self.assertIn("save the file you got back there, or name it", self.errors.getvalue())
        os.utime(self.write("reel/out/reel.notes.json"), (1000, 1000))
        self.write("reel/out/reel.notes (1).json", notes=[])
        self.assertEqual(main(["notes", "reel"]), 0)
        self.assertIn("Note: 2 files with notes", self.output.getvalue())
        self.assertIn("[OK] reel.notes (1).json: 0 notes, in the order of the film", self.output.getvalue())

    def test_file_name_from_another_person_is_cleaned(self) -> None:
        self.write("reel/out/reel.notes.json")
        path = self.write("reel/out/reel.notes\u202e.json")
        os.utime(path, (path.stat().st_mtime + 60,) * 2)
        self.assertEqual(main(["notes", "reel"]), 0)
        self.assertEqual(self.output.getvalue().count("reel.notes.json"), 2)
        path.write_text("{}", encoding="utf-8")
        os.utime(path, (path.stat().st_mtime + 60,) * 2)
        self.assertEqual(main(["notes", "reel"]), 2)
        self.assertNotIn("\u202e", self.output.getvalue() + self.errors.getvalue())

    def test_notes_about_another_film_give_a_warning(self) -> None:
        self.write("back.json", project="other\x1b[2J", film="0" * 12)
        self.assertEqual(main(["notes", "reel", "back.json"]), 0)
        self.assertIn('[WARN] the notes are about "other[2J" and not about reel', self.errors.getvalue())
        self.assertIn("[WARN] the notes are about another version of reel.mp4", self.errors.getvalue())

    def test_wrong_file_and_project_are_explained(self) -> None:
        touch(Path("back.json"), b"Larger logo")
        self.assertEqual((main(["notes", "reel", "back.json"]), main(["notes", "none"])), (2, 2))
        self.assertIn("[FAIL] back.json: invalid JSON", self.errors.getvalue())
        self.assertIn("the project folder does not exist: none", self.errors.getvalue())


if __name__ == "__main__":
    unittest.main()
