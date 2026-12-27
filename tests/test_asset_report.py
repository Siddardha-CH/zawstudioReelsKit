import contextlib
import io
import json
import os
import subprocess
import tempfile
import unittest
from collections.abc import Iterable, Sequence
from pathlib import Path
from unittest import mock

from reelskit.cli.app import main
from reelskit.cli.asset_report import SHORT_LIST
from reelskit.project import asset_report
from reelskit.project.asset_report import Asset
from reelskit.project.assets import sha256_file
from reelskit.project.workspace import THEME
from support import film_with_shared_files, touch


def link_folder(link: Path, target: Path) -> None:
    """Link a folder without the rights that Windows asks for a symbolic link."""
    if os.name == "nt":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True, check=True)
    else:
        link.symlink_to(target, target_is_directory=True)


def paths(assets: Iterable[Asset]) -> list[str]:
    return [asset.path for asset in assets]


def groups(found: Sequence[Sequence[Asset]]) -> list[list[str]]:
    return [paths(group) for group in found]


class ReportTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def write(self, name: str, content: str = "") -> None:
        touch(self.root / name, content.encode())


class AssetReportTests(ReportTestCase):
    def test_equal_files_are_shown_with_their_projects(self) -> None:
        self.write("work/assets/music/song.mp3", "the same song")
        self.write("work/projects/autumn/assets/track.mp3", "the same song")
        self.write("work/assets/music/other.mp3", "another  song")
        self.write("work/projects/spring/film/style.css", ".a { src: url(../../../assets/music/song.mp3) }")
        self.write("work/projects/autumn/film/index.html", '<audio src="../assets/track.mp3">')
        self.write("work/projects/winter/film/index.html", '<audio src="/work/assets/music/song.mp3">')
        report = asset_report.search(self.root)
        self.assertEqual(
            groups(report.equal), [["work/assets/music/song.mp3", "work/projects/autumn/assets/track.mp3"]]
        )
        self.assertEqual(report.usage["work/assets/music/song.mp3"].certain, {"spring", "winter"})
        self.assertEqual(report.usage["work/projects/autumn/assets/track.mp3"].certain, {"autumn"})
        self.assertEqual(paths(report.unused), ["work/assets/music/other.mp3"])
        self.assertEqual((report.projects, report.problems), (3, []))

    def test_file_of_an_earlier_version_is_only_maybe_used(self) -> None:
        new, old, own = (
            "work/assets/photos/new.jpg",
            "work/assets/photos/old.jpg",
            "work/projects/spring/assets/own.png",
        )
        for size, name in enumerate((new, old, own), 1):
            self.write(name, "x" * size)
        self.write("work/projects/spring/film/index.html", f'<img src="/{new}">')
        self.write("work/projects/spring/out/spring-v01.json", f'{{"files": ["assets/own.png", "{old}", "{new}"]}}')
        report = asset_report.search(self.root)
        self.assertEqual((paths(report.maybe_used), report.unused), ([own, old], []))
        self.assertEqual(report.usage[new], ({"spring"}, set()))

    def test_no_file_of_a_text_film_looks_unused(self) -> None:
        film, names = film_with_shared_files(self.root)
        self.write("work/projects/spring/data/film.json", json.dumps(film))
        report = asset_report.search(self.root)
        users = {path: {THEME.as_posix()} if Path(path).stem in ("title", "logo") else {"spring"} for path in names}
        self.assertEqual(len(report.assets), 9)
        self.assertEqual(
            {path: usage.certain for path, usage in report.usage.items()},
            {asset.path: users[asset.path] for asset in report.assets},
        )

    def test_clips_sounds_and_opened_folders_of_an_animated_film_are_used(self) -> None:
        for name in ("video/walk.mp4", "music/song.wav", "photos/day-1.jpg", "voice/other.wav"):
            self.write(f"work/assets/{name}", name)
        project = "work/projects/spring"
        self.write(f"{project}/data/motion.json", '{"allow_folders": ["work/assets/photos"]}')
        self.write(f"{project}/film/index.html", "<script>clip('/work/assets/video/walk.mp4')</script>")
        self.write(f"{project}/film/score.py", 'SONG = Path("work") / "assets" / "music" / "song.wav"')
        report = asset_report.search(self.root)
        self.assertEqual(paths(report.unused), ["work/assets/voice/other.wav"])
        self.assertEqual(report.usage["work/assets/video/walk.mp4"].certain, {"spring"})

    def test_file_with_a_size_of_its_own_is_not_read(self) -> None:
        for name, content in (("a.mp3", "1"), ("b.mp3", "22"), ("c.mp3", "33"), ("empty.mp3", ""), ("none.mp3", "")):
            self.write(f"work/assets/music/{name}", content)
        with mock.patch("reelskit.project.asset_report.sha256_file", wraps=sha256_file) as read:
            self.assertEqual(asset_report.search(self.root).equal, [])
        self.assertEqual([call.args[0].name for call in read.call_args_list], ["b.mp3", "c.mp3"])

    def test_the_most_wasted_space_and_the_largest_unused_file_come_first(self) -> None:
        for name, content in (("a", "s" * 9), ("b", "s" * 9), ("c", "xx"), ("d", "l" * 50), ("e", "l" * 50)):
            self.write(f"work/assets/video/{name}.mp4", content)
        report = asset_report.search(self.root)
        found = [f"work/assets/video/{name}.mp4" for name in "deabc"]
        self.assertEqual(groups(report.equal), [found[:2], found[2:4]])
        self.assertEqual(paths(report.unused), found)
        self.assertEqual(asset_report.total_size(report.unused), 120)

    def test_texts_and_files_outside_the_asset_folders_are_not_reported(self) -> None:
        for name in ("fonts/OFL.txt", "fonts/a.woff2", "manifest.json", "copy/a.yaml", ".cache/b.png", "Thumbs.db"):
            self.write(f"work/assets/{name}", "x")
        for name in ("film/page.png", "video/clip.mp4", "out/reel.mp4", "assets/node_modules/a.png", "assets/c.svg"):
            self.write(f"work/projects/spring/{name}", "x")
        self.write("examples/assets/fonts/b.woff2", "x")
        found = paths(asset_report.search(self.root).assets)
        self.assertEqual(found, ["work/assets/fonts/a.woff2", "work/projects/spring/assets/c.svg"])

    def test_examples_and_shared_style_sheets_use_assets_too(self) -> None:
        self.write("examples/film/data/film.json", '{"font": "work/assets/fonts/a.woff2"}')
        self.write("work/assets/brand/brand.css", "@font-face { src: url('../fonts/a.woff2') }")
        self.write("work/assets/fonts/a.woff2", "x")
        report = asset_report.search(self.root)
        self.assertEqual(
            report.usage["work/assets/fonts/a.woff2"].certain, {"examples/film", "work/assets/brand/brand.css"}
        )
        self.assertEqual(report.projects, 1)

    def test_one_more_folder_with_projects(self) -> None:
        self.write("work/assets/brand/a.svg", "x")
        self.write("clients/spring/film/index.html", '<img src="/work/assets/brand/a.svg"><img src="../assets/b.svg">')
        self.write("clients/spring/assets/b.svg", "x")
        self.assertEqual(paths(asset_report.search(self.root).unused), ["work/assets/brand/a.svg"])
        for folder in (Path("clients"), self.root / "clients"):
            with self.subTest(folder=folder.name):
                report = asset_report.search(self.root, folder)
                self.assertEqual(report.unused, [])
                self.assertEqual(report.usage["work/assets/brand/a.svg"].certain, {"clients/spring"})
                self.assertEqual(groups(report.equal), [["clients/spring/assets/b.svg", "work/assets/brand/a.svg"]])

    def test_usual_folder_given_again_changes_nothing(self) -> None:
        self.write("work/projects/spring/film/index.html", '<img src="../assets/a.svg">')
        self.write("work/projects/spring/assets/a.svg", "x")
        usual = asset_report.search(self.root)
        for folder in ("work/projects", "work", "examples", "."):
            (self.root / folder).mkdir(exist_ok=True)
            with self.subTest(folder=folder):
                self.assertEqual(asset_report.search(self.root, Path(folder)), usual)

    def test_wrong_projects_folder_is_explained(self) -> None:
        with self.assertRaisesRegex(ValueError, "cannot find the folder clients, give the folder that holds"):
            asset_report.search(self.root, Path("clients"))
        with self.assertRaisesRegex(ValueError, "is outside of .*, run the command in a folder that holds work/ and"):
            asset_report.search(self.root, self.root.parent)

    def test_link_is_not_followed(self) -> None:
        self.write("elsewhere/film/index.html", '<img src="/work/assets/brand/a.svg">')
        self.write("work/assets/brand/a.svg", "x")
        (self.root / "work/projects").mkdir()
        link_folder(self.root / "work/projects/spring", self.root / "elsewhere")
        report = asset_report.search(self.root)
        self.assertEqual(paths(report.unused), ["work/assets/brand/a.svg"])
        self.assertEqual(len(report.problems), 1)
        self.assertIn("work/projects/spring is a link and was not followed, so assets", report.problems[0])

    def test_asset_named_through_a_linked_folder_is_used(self) -> None:
        self.write("work/assets/brand/a.svg", "x")
        self.write("work/projects/spring/film/index.html", '<img src="shared/a.svg">')
        link_folder(self.root / "work/projects/spring/film/shared", self.root / "work/assets/brand")
        self.assertEqual(asset_report.search(self.root).usage["work/assets/brand/a.svg"].certain, {"spring"})

    def test_missing_ffmpeg_leaves_out_only_the_similar_pictures(self) -> None:
        for name, content in (("a.png", "x"), ("b.png", "x"), ("c.png", "another")):
            self.write(f"work/assets/photos/{name}", content)
        with mock.patch("shutil.which", return_value=None):
            report = asset_report.search(self.root)
        self.assertEqual((len(report.equal), report.similar, len(report.unused)), (1, [], 3))
        self.assertEqual(len(report.problems), 1)
        self.assertIn("similar pictures were not searched, because ffmpeg is missing", report.problems[0])


class CommandTests(ReportTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.enterContext(contextlib.chdir(self.root))

    def report(self, *options: str, code: int = 0) -> tuple[str, str]:
        with (
            contextlib.redirect_stdout(io.StringIO()) as output,
            contextlib.redirect_stderr(io.StringIO()) as errors,
        ):
            self.assertEqual(main(["assets", "report", *options]), code)
        return output.getvalue(), errors.getvalue()

    def test_report_names_files_sizes_and_projects_and_deletes_nothing(self) -> None:
        self.write("work/assets/music/song.mp3", "s" * 1500)
        self.write("work/assets/music/copy.mp3", "s" * 1500)
        self.write("work/assets/music/hit.mp3", "h" * 20)
        self.write("work/projects/spring/film/index.html", '<audio src="/work/assets/music/song.mp3">')
        self.write("work/projects/autumn/film/score.py", 'HIT = SOUNDS / "hit.mp3"')
        before = {file: file.read_bytes() for file in self.root.rglob("*") if file.is_file()}
        output, errors = self.report()
        self.assertEqual(errors, "")
        self.assertEqual(
            output.splitlines(),
            [
                "Equal files (1 group)",
                "",
                "Group  Size    File                        Used by",
                "-----  ------  --------------------------  -------",
                "1      1.5 kB  work/assets/music/copy.mp3  nobody",
                "1      1.5 kB  work/assets/music/song.mp3  spring",
                "",
                "Maybe used, named only in part or by an earlier version of a film (1 file, 20 B)",
                "",
                "Size  File                       Used by",
                "----  -------------------------  ------------",
                "20 B  work/assets/music/hit.mp3  maybe autumn",
                "",
                "Not used (1 file, 1.5 kB)",
                "",
                "Size    File",
                "------  --------------------------",
                "1.5 kB  work/assets/music/copy.mp3",
                "",
                "Nothing was deleted. Look at a file before you delete it: a film that is packed, "
                "in another folder (--projects-root) or on another computer can still use it.",
                "[OK] compared 3 assets (3.0 kB), searched 2 projects",
            ],
        )
        self.assertEqual({file: file.read_bytes() for file in self.root.rglob("*") if file.is_file()}, before)

    def test_long_lists_are_cut_without_all(self) -> None:
        for number in range(SHORT_LIST + 5):
            self.write(f"work/assets/music/{number}.mp3", "x" * (number + 1))
        output, _ = self.report()
        self.assertEqual(output.count(".mp3"), SHORT_LIST)
        self.assertIn("... and 5 more files, add --all to see everything", output)
        output, _ = self.report("--all")
        self.assertEqual(output.count(".mp3"), SHORT_LIST + 5)
        self.assertNotIn("--all", output)

    def test_cut_list_shows_whole_groups(self) -> None:
        for size, copies in ((9, 3), (5, SHORT_LIST - 4), (1, 3)):
            for number in range(copies):
                self.write(f"work/assets/music/{size}-{number}.mp3", "x" * size)
        equal = self.report()[0].partition("Not used")[0]
        self.assertEqual(equal.count(".mp3"), SHORT_LIST - 1)
        self.assertIn("... and 3 more files, add --all", equal)

    def test_group_larger_than_the_list_is_cut(self) -> None:
        for number in range(SHORT_LIST + 1):
            self.write(f"work/assets/music/{number}.mp3", "x")
        equal = self.report()[0].partition("Not used")[0]
        self.assertEqual(equal.count(".mp3"), SHORT_LIST)
        self.assertIn("... and 1 more file, add --all", equal)

    def test_empty_folder_says_where_to_run_the_command(self) -> None:
        output, errors = self.report()
        self.assertEqual(output, "")
        self.assertEqual(errors, "[WARN] found no assets, run the command in the folder that holds work/assets/\n")
        self.assertEqual(list(self.root.iterdir()), [])

    def test_missing_projects_are_named_because_every_asset_looks_unused(self) -> None:
        self.write("work/assets/brand/a.svg", "x")
        self.write("clients/spring/film/index.html", '<img src="/work/assets/brand/a.svg">')
        output, errors = self.report()
        self.assertIn("Not used (1 file, 1 B)", output)
        self.assertIn("[WARN] found no projects in work/projects/, so the assets look unused", errors)
        output, errors = self.report("--projects-root", "clients")
        self.assertNotIn("Not used", output)
        self.assertEqual(errors, "")

    def test_wrong_projects_folder_stops_the_command(self) -> None:
        _, errors = self.report("--projects-root", "clients", code=2)
        self.assertIn("[FAIL] cannot find the folder clients", errors)


if __name__ == "__main__":
    unittest.main()
