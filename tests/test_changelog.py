import contextlib
import io
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from support import ROOT, load_script, touch

changelog = load_script("changelog")
review_pr = load_script("review_pr")

TODAY = date(2026, 12, 24)
BEFORE = "# Changelog\n\n## [Unreleased]\n\n## [1.1.0] - 2026-12-01\n\n### Fixed\n\n- Margins.\n"
AFTER = """# Changelog

## [Unreleased]

## [1.2.0] - 2026-12-24

### Added

- Captions.

### Fixed

- Żółty text in two lines.
- Sound.

## [1.1.0] - 2026-12-01

### Fixed

- Margins.
"""


class ChangelogTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        touch(self.root / "CHANGELOG.md", BEFORE.encode())
        touch(self.root / "changelog/README.md")

    def add(self, name: str, text: str) -> Path:
        return touch(self.root / "changelog" / name, text.encode())

    def release(self, version: str = "1.2.0") -> str:
        changelog.release(version, TODAY, self.root)
        return (self.root / "CHANGELOG.md").read_bytes().decode()

    def test_release_moves_the_files_under_the_new_version(self) -> None:
        self.add("sound.fixed.md", "\ufeffSound.\r\n")
        self.add("captions.added.md", "Captions.")
        self.add("letters.fixed.md", "Żółty text\nin two lines.\n")
        self.assertEqual(self.release(), AFTER)
        self.assertEqual([path.name for path in (self.root / "changelog").iterdir()], ["README.md"])

    def test_nothing_changes_when_a_file_is_wrong(self) -> None:
        good = self.add("sound.fixed.md", "Sound.")
        cases = {
            "covers.md": "Covers.",
            "covers.new.md": "Covers.",
            "empty.added.md": "\ufeff \n",
            "bullets.added.md": "- Covers.\n- Grids.",
            "heading.added.md": "### Added\n\nCovers.",
        }
        for name, text in cases.items():
            with self.subTest(name=name):
                wrong = self.add(name, text)
                with self.assertRaisesRegex(ValueError, name):
                    self.release()
                self.assertEqual((self.root / "CHANGELOG.md").read_bytes().decode(), BEFORE)
                self.assertTrue(good.is_file())
                wrong.unlink()

    def test_a_file_in_another_encoding_is_named(self) -> None:
        touch(self.root / "changelog/letters.fixed.md", "Żółty".encode("cp1250"))
        with self.assertRaisesRegex(ValueError, "letters.fixed.md is not saved as UTF-8"):
            self.release()

    def test_system_files_are_ignored(self) -> None:
        self.add("sound.fixed.md", "Sound.")
        touch(self.root / "changelog/.DS_Store")
        self.assertIn("- Sound.", self.release())

    def test_unfinished_release_says_how_to_undo_it(self) -> None:
        errors = io.StringIO()
        self.enterContext(mock.patch.object(sys, "argv", ["changelog.py", "1.2.0"]))
        self.enterContext(mock.patch.object(changelog, "release", side_effect=PermissionError("in use")))
        self.enterContext(contextlib.redirect_stderr(errors))
        self.assertEqual(changelog.main(), 1)
        self.assertIn("git restore CHANGELOG.md changelog", errors.getvalue())

    def test_release_needs_changes_and_a_new_full_version(self) -> None:
        with self.assertRaisesRegex(ValueError, "no changes"):
            self.release()
        self.add("sound.fixed.md", "Sound.")
        for version, message in (("1.2", "does not look like"), ("1.1.0", "already has")):
            with self.subTest(version=version), self.assertRaisesRegex(ValueError, message):
                self.release(version)

    def test_files_in_the_repository_are_correct(self) -> None:
        changelog.entries(changelog.waiting(ROOT))

    def test_review_accepts_the_same_names(self) -> None:
        for section in changelog.SECTIONS:
            name = f"short-name.{section.lower()}.md"
            with self.subTest(name=name):
                self.assertTrue(changelog.NAME.fullmatch(name))
                self.assertTrue(review_pr.CHANGE_FILE.fullmatch(f"changelog/{name}"))


if __name__ == "__main__":
    unittest.main()
