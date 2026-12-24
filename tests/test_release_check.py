import tempfile
import unittest
from pathlib import Path

from support import load_script, touch

release_check = load_script("release_check")

CHANGELOG = """# Changelog

## [Unreleased]

## [1.2.0] - 2026-12-22

### Added
- Captions.

## [1.1.0] - 2026-12-01

### Fixed
- Margins.
"""


class ReleaseCheckTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        touch(self.root / "pyproject.toml", b'[project]\nversion = "1.2.0"\n')
        touch(self.root / "src/reelskit/__init__.py", b'__version__ = "1.2.0"\n')
        touch(self.root / "CHANGELOG.md", CHANGELOG.encode())

    def test_matching_versions_pass(self) -> None:
        self.assertEqual(release_check.problems("v1.2.0", self.root), [])

    def test_every_place_with_another_version_is_named(self) -> None:
        found = " ".join(release_check.problems("v1.3.0", self.root))
        for place in ("pyproject.toml", "__init__.py", "CHANGELOG.md"):
            self.assertIn(place, found)

    def test_tag_must_be_a_full_version(self) -> None:
        self.assertIn("does not look like", release_check.problems("v1.2", self.root)[0])

    def test_changes_left_under_unreleased_stop_the_release(self) -> None:
        changelog = CHANGELOG.replace("## [Unreleased]\n", "## [Unreleased]\n\n### Added\n- Covers.\n")
        touch(self.root / "CHANGELOG.md", changelog.encode())
        self.assertIn("[Unreleased]", " ".join(release_check.problems("v1.2.0", self.root)))

    def test_version_without_changes_is_refused(self) -> None:
        touch(self.root / "CHANGELOG.md", b"## [Unreleased]\n\n## [1.2.0] - 2026-12-22\n")
        self.assertIn("no changes", " ".join(release_check.problems("v1.2.0", self.root)))

    def test_change_files_left_behind_stop_the_release(self) -> None:
        touch(self.root / "changelog/README.md")
        self.assertEqual(release_check.problems("v1.2.0", self.root), [])
        touch(self.root / "changelog/covers.added.md")
        self.assertIn("changelog/ still has changes", " ".join(release_check.problems("v1.2.0", self.root)))


if __name__ == "__main__":
    unittest.main()
