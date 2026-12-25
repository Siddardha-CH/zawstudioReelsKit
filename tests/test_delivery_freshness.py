import json
import os
import tempfile
import time
import unittest
from pathlib import Path

from reelskit.delivery.freshness import changed_input
from reelskit.delivery.loop_preview import MARK
from support import film_with_shared_files, touch

RENDERED = 1_000_000


class ChangedInputTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.project = self.root / "projects/reel"
        self.file("projects/reel/data/film.json", -9, json.dumps({"scenes": [{"image": "shared/logo.png"}]}))
        self.film = self.file("projects/reel/out/reel.mp4", 0)

    def file(self, name: str, seconds: int, content: str = "x") -> Path:
        """Create a file that is this much newer than the film."""
        path = touch(self.root / name, content.encode())
        self.save_at(path, seconds)
        return path

    def save_at(self, path: Path, seconds: int) -> None:
        os.utime(path, (RENDERED + seconds, RENDERED + seconds))

    def changed(self) -> Path | None:
        return changed_input(self.project, self.film, self.root)

    def test_film_newer_than_its_files_is_up_to_date(self) -> None:
        self.file("projects/reel/film/index.html", -1)
        self.file("shared/logo.png", 0)
        self.assertIsNone(self.changed())

    def test_newest_changed_file_of_the_project_is_named(self) -> None:
        self.file("projects/reel/data/captions.json", 5)
        page = self.file("projects/reel/film/parts/zażółć.js", 9)
        self.assertEqual(self.changed(), page)

    def test_file_elsewhere_counts_when_the_film_names_it(self) -> None:
        self.file("shared/other.png", 9)
        self.assertIsNone(self.changed())
        logo = self.file("shared/logo.png", 1)
        self.assertEqual(self.changed(), logo)

    def test_every_shared_file_of_a_text_film_counts(self) -> None:
        film, names = film_with_shared_files(self.root)
        self.file("projects/reel/data/film.json", -9, json.dumps(film))
        for name in names:
            self.save_at(self.root / name, -9)
        self.assertIsNone(self.changed())
        for name in names:
            with self.subTest(name=name):
                self.save_at(self.root / name, 9)
                self.assertEqual(self.changed(), self.root / name)
                self.save_at(self.root / name, -9)

    def test_file_elsewhere_counts_when_the_page_or_the_score_names_it(self) -> None:
        self.file("projects/reel/data/motion.json", -5, '{"page": "projects/reel/film/index.html"}')
        self.file(
            "projects/reel/film/index.html", -5, """<link href="/shared/look.css"><script>clip('/shared/walk.mp4')"""
        )
        self.file("projects/reel/film/score.py", -5, 'SONG = "shared/song.wav"')
        self.file("shared/look.css", -5, "h1 { background: url(photo.png) }")
        self.file("shared/other.wav", 9)
        self.assertIsNone(self.changed())
        for name in ("walk.mp4", "song.wav", "photo.png"):
            with self.subTest(name=name):
                path = self.file(f"shared/{name}", 9)
                self.assertEqual(self.changed(), path)
                path.unlink()

    def test_beats_count_only_when_the_code_names_them(self) -> None:
        beats = self.file("projects/reel/data/beats.json", 9)
        self.assertIsNone(self.changed())
        self.file("projects/reel/film/index.html", -5, "<script>fetch('../data/beats.json')</script>")
        self.assertEqual(self.changed(), beats)

    def test_results_notes_and_hidden_files_do_not_count(self) -> None:
        names = ["out/cover.png", "brief.md", ".cache/page.js", "film/.DS_Store", "film/.cache/page.js"]
        names += ["film/__pycache__/score.pyc", "film/lib/node_modules/gsap/index.js", "assets/Thumbs.db"]
        for name in (*names, "assets/~$text.docx", "~$brief.docx"):
            with self.subTest(name=name):
                self.file(f"projects/reel/{name}", 9)
                self.assertIsNone(self.changed())

    def test_loop_preview_next_to_a_clip_does_not_count(self) -> None:
        self.file("projects/reel/assets/take.loop.mp4", 9, MARK)
        self.assertIsNone(self.changed())
        own = self.file("projects/reel/assets/own.loop.mp4", 9)
        self.assertEqual(self.changed(), own)

    def test_file_next_to_the_folders_counts_when_it_is_code_or_the_code_names_it(self) -> None:
        self.file("projects/reel/film/index.html", -5, '<img src="../logo%20one.png"> <img src="../żółw.png">')
        for name in ("publish.md", "preview.gif", "cover.png"):
            self.file(f"projects/reel/{name}", 9)
        self.assertIsNone(self.changed())
        for name in ("logo one.png", "żółw.png", "start.js", "sounds.py"):
            with self.subTest(name=name):
                path = self.file(f"projects/reel/{name}", 9)
                self.assertEqual(self.changed(), path)
                path.unlink()

    def test_older_file_counts_when_it_came_after_the_render(self) -> None:
        self.file("projects/reel/assets/logo.png", -9)
        for name, seconds, up_to_date in (
            ("the film is newer than all files", 30, True),
            ("the files came after the film", -30, False),
            ("the film was copied with them", -120, True),
        ):
            with self.subTest(name):
                rendered = time.time() + seconds
                os.utime(self.film, (rendered, rendered))
                self.assertEqual(self.changed() is None, up_to_date)


if __name__ == "__main__":
    unittest.main()
