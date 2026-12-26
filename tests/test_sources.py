import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from reelskit.project import sources
from reelskit.project.assets import sha256_file
from reelskit.project.design_tokens import EXTENSION
from reelskit.project.sources import SourceFile, Sources, differences, not_compared, snapshot
from reelskit.project.workspace import THEME
from support import ROOT, touch

if sys.platform == "win32":
    import _winapi


def link_folder(link: Path, target: Path) -> None:
    """Make a link to a folder. Windows allows a junction to everybody, but a symbolic link only to some users."""
    link.parent.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        _winapi.CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)


def paths(files: tuple[sources.SourceFile, ...]) -> list[str]:
    return [file.path for file in files]


class SourcesTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.project = self.root / "work" / "projects" / "żółw"
        self.write("data/film.json", "{}")

    def write(self, name: str, content: str) -> Path:
        return touch(self.project / name, content.encode())

    def asset(self, name: str) -> Path:
        return touch(self.root / name, name.encode())

    def snapshot(self) -> Sources:
        return snapshot(self.project, self.root)


class SnapshotTests(SourcesTestCase):
    def test_project_files_are_recorded_without_films_and_hidden_files(self) -> None:
        self.write("film/scena 1.html", "")
        self.write("film/out/part.js", "")
        for name in (
            "out/film.mp4",
            "out/film-v01.json",
            ".env",
            ".cache/a.txt",
            "film/__pycache__/a.pyc",
            "Thumbs.db",
        ):
            self.write(name, "")
        found = self.snapshot()
        self.assertEqual(paths(found.project_files), ["data/film.json", "film/out/part.js", "film/scena 1.html"])
        self.assertEqual(found.project_files[0].sha256, sha256_file(self.project / "data/film.json"))
        self.assertEqual(found.assets, ())

    def test_shared_files_named_in_json_are_assets(self) -> None:
        names = ["work/assets/fonts/Główny.ttf", "work/assets/music/it's.wav"]
        for name in (*names, "work/assets/photos/unused.png"):
            self.asset(name)
        content = {"font": names[0], "audio": {"file": names[1]}, "logo": "work/assets/none.png", "text": "work"}
        for ascii_only in (True, False):
            with self.subTest(ascii_only=ascii_only):
                self.write("data/film.json", json.dumps(content, ensure_ascii=ascii_only))
                self.assertEqual(paths(self.snapshot().assets), names)

    def test_links_of_a_page_are_followed_into_its_stylesheets(self) -> None:
        for name in ("fonts/A.woff2", "photos/two words.png", "photos/b.png", "photos/c.svg", "photos/d.jpg"):
            self.asset(f"work/assets/{name}")
        touch(self.root / "work/assets/brand.css", b"@font-face { src: url(fonts/A.woff2?v=2#x) }")
        self.write(
            "film/index.html",
            """<p>Don't stop</p><link href=/work/assets/brand.css><img src='/work/assets/photos/two%20words.png'>
            <script>show("../../../assets/photos/b.png", `/work/assets/photos/c.svg`)</script>
            <i style="background: url('/work/assets/photos/d.jpg')"></i><img src="https://example.com/e.png">""",
        )
        expected = [
            "brand.css",
            "fonts/A.woff2",
            "photos/b.png",
            "photos/c.svg",
            "photos/d.jpg",
            "photos/two words.png",
        ]
        self.assertEqual(paths(self.snapshot().assets), [f"work/assets/{name}" for name in expected])

    def test_pictures_for_large_screens_and_names_with_signs_are_assets(self) -> None:
        names = ["work/assets/photos/a&b.png", "work/assets/photos/large.png", "work/assets/photos/small.png"]
        for name in names:
            self.asset(name)
        self.write(
            "film/index.html",
            """<img srcset="/work/assets/photos/small.png 1x, /work/assets/photos/large.png 2x">
            <img src="/work/assets/photos/a&amp;b.png">""",
        )
        self.assertEqual(paths(self.snapshot().assets), names)

    def test_the_theme_is_recorded_with_the_font_that_the_film_uses(self) -> None:
        fonts = {
            name: {"$value": name, "$extensions": {EXTENSION: {"file": f"work/assets/fonts/{name}.ttf"}}}
            for name in ("title", "body")
        }
        touch(self.root / THEME, json.dumps({"font": {"$type": "fontFamily", **fonts}}).encode())
        for name in fonts:
            self.asset(f"work/assets/fonts/{name}.ttf")
        self.assertEqual(self.snapshot().assets, ())
        for path, text in (
            ("data/film.json", '{"font": "brand.title"}'),
            ("film/index.html", "<style>h1 { font-family: var(--brand-font-title) }</style>"),
        ):
            with self.subTest(path):
                file = self.write(path, text)
                self.assertEqual(paths(self.snapshot().assets), [THEME.as_posix(), "work/assets/fonts/title.ttf"])
                file.write_text("{}", encoding="utf-8")

    def test_an_own_theme_file_of_the_project_is_recorded(self) -> None:
        self.write("data/theme.json", "{}")
        self.assertEqual(paths(self.snapshot().project_files), ["data/film.json", "data/theme.json"])

    def test_assets_in_a_linked_folder_are_recorded(self) -> None:
        touch(self.root / "disk/music/song.mp3")
        link_folder(self.root / "work/assets", self.root / "disk")
        self.write("data/film.json", '{"audio": "work/assets/music/song.mp3"}')
        self.assertEqual(paths(self.snapshot().assets), ["work/assets/music/song.mp3"])

    def test_files_outside_the_run_folder_are_never_recorded(self) -> None:
        outside = touch(self.root / "private.txt")
        inner = self.root / "work"
        self.write("data/film.json", json.dumps({"a": str(outside), "b": "../private.txt"}))
        self.assertEqual(snapshot(self.project, inner).assets, ())
        elsewhere = Path(self.enterContext(tempfile.TemporaryDirectory()))
        found = snapshot(self.project, elsewhere)
        self.assertEqual((paths(found.project_files), found.assets), (["data/film.json"], ()))

    def test_damaged_json_and_binary_text_are_only_hashed(self) -> None:
        self.write("data/film.json", "{")
        touch(self.project / "film/film.js", b"\xff\xfe\x00'")
        self.assertEqual(paths(self.snapshot().project_files), ["data/film.json", "film/film.js"])


class UnreadableTests(SourcesTestCase):
    def test_linked_folders_are_entered_and_never_followed_in_a_circle(self) -> None:
        footage = self.root / "footage"
        for name in ("a.mov", "day 2/b.mov"):
            touch(footage / name)
        link_folder(self.project / "video/raw", footage)
        link_folder(self.project / "video/all", self.root / "work")
        link_folder(self.project / "video/itself", self.project / "video")
        link_folder(footage / "day 2/up", footage)
        link_folder(footage / "film", self.project)
        self.assertEqual(
            self.sums(), dict.fromkeys(["video/raw/a.mov", "video/raw/day 2/b.mov"], sha256_file(footage / "a.mov"))
        )

    def sums(self) -> dict[str, str | None]:
        """Return the sums without the file that every test has."""
        found = {file.path: file.sha256 for file in self.snapshot().project_files}
        del found["data/film.json"]
        return found

    def test_two_folders_that_link_each_other_are_entered_once(self) -> None:
        first, second = touch(self.root / "first/a.mov"), touch(self.root / "second/b.mov")
        link_folder(first.parent / "other", second.parent)
        link_folder(second.parent / "other", first.parent)
        link_folder(self.project / "video", first.parent)
        self.assertEqual(list(self.sums()), ["video/a.mov", "video/other/b.mov"])

    def test_link_to_a_missing_folder_has_no_sum(self) -> None:
        target = self.root / "disk"
        target.mkdir()
        link_folder(self.project / "video/raw", target)
        target.rmdir()
        self.assertEqual(self.sums(), {"video/raw": None})
        self.assertEqual(self.snapshot().unread, {"video/raw"})

    def test_open_file_has_no_sum_and_names_no_assets(self) -> None:
        self.asset("work/assets/A.ttf")
        self.write("data/film.json", json.dumps(["work/assets/A.ttf"]))
        before = self.snapshot()
        with mock.patch.object(Path, "open", side_effect=PermissionError):
            found = self.snapshot()
        self.assertEqual((found.project_files, found.assets), ((SourceFile("data/film.json", None),), ()))
        self.assertEqual(not_compared(before, found), ["data/film.json"])

    def test_folder_that_cannot_be_opened_stands_for_its_files(self) -> None:
        self.write("video/a.mov", "")
        self.write("videos.txt", "")
        before = self.snapshot()
        real = os.scandir

        def scandir(path: str) -> object:
            if Path(path).name == "video":
                raise PermissionError(13, "Permission denied", str(path))
            return real(path)

        with mock.patch.object(os, "scandir", scandir):
            found = self.snapshot()
        self.assertEqual(paths(found.project_files), ["data/film.json", "video", "videos.txt"])
        for old, new in ((before, found), (found, before)):
            self.assertEqual((differences(old, new), not_compared(old, new)), ([], ["video"]))

    def test_lock_files_of_office_programs_are_left_out(self) -> None:
        self.write("~$brief.docx", "")
        self.assertEqual(self.sums(), {})


class DifferenceTests(SourcesTestCase):
    def test_every_kind_of_change_is_named(self) -> None:
        font, logo = self.asset("work/assets/A.ttf"), self.asset("work/assets/logo.png")
        self.write("data/film.json", json.dumps([font.relative_to(self.root).as_posix()]))
        self.write("brief.md", "old")
        before = self.snapshot()
        self.assertEqual(differences(before, self.snapshot()), [])
        touch(font, b"other font")
        (self.project / "brief.md").unlink()
        self.write("data/film.json", json.dumps([str(file.relative_to(self.root)) for file in (font, logo)]))
        self.write("film/film.js", "")
        expected = ["changed data/film.json", "added film/film.js", "removed brief.md"]
        expected += ["changed work/assets/A.ttf", "added work/assets/logo.png"]
        self.assertEqual(differences(before, self.snapshot()), expected)


class GitTests(SourcesTestCase):
    def setUp(self) -> None:
        """Hide the git variables of the caller. They can point to another repository, for example in a git hook."""
        super().setUp()
        own = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
        self.enterContext(mock.patch.dict(os.environ, own, clear=True))

    def git(self, *arguments: str) -> str:
        identity = ("-c", "user.name=Test", "-c", "user.email=", "-c", "commit.gpgsign=false")
        command = ["git", *identity, *arguments]
        return subprocess.run(command, cwd=self.root, check=True, capture_output=True, text=True).stdout.strip()

    @unittest.skipUnless(shutil.which("git"), "git is not installed")
    def test_commit_is_known_only_for_a_project_that_git_tracks(self) -> None:
        self.git("init", "-q")
        self.assertIsNone(self.snapshot().commit)
        self.git("add", ".")
        self.assertIsNone(self.snapshot().commit, "there is no commit yet")
        self.git("commit", "-q", "-m", "First")
        found = self.snapshot()
        self.assertEqual((found.commit, found.uncommitted_changes), (self.git("rev-parse", "HEAD"), False))
        self.write("data/film.json", "[]")
        self.assertTrue(self.snapshot().uncommitted_changes)
        ignored = touch(self.root / "other/data/film.json").parents[1]
        self.assertEqual(snapshot(ignored, self.root).commit, None)

    def test_missing_or_broken_git_changes_nothing_else(self) -> None:
        for found, program in (("no program", None), ("not git", str(touch(self.root / "git.txt")))):
            with self.subTest(found), mock.patch.object(shutil, "which", return_value=program):
                result = self.snapshot()
                self.assertEqual((result.commit, result.uncommitted_changes), (None, False))
                self.assertEqual(paths(result.project_files), ["data/film.json"])

    @unittest.skipUnless(shutil.which("git"), "git is not installed")
    def test_versions_are_ignored_by_git(self) -> None:
        self.git("init", "-q")
        shutil.copyfile(ROOT / ".gitignore", self.root / ".gitignore")
        folders = ("work/projects/reel", "examples/text-film", "elsewhere/reel")
        names = [f"{folder}/out/reel-v01.{kind}" for folder in folders for kind in ("mp4", "json")]
        self.assertEqual(self.git("check-ignore", *names).splitlines(), names)


if __name__ == "__main__":
    unittest.main()
