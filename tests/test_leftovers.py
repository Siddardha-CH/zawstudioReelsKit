import contextlib
import os
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

from reelskit.delivery.loop_preview import MARK
from reelskit.project import leftovers
from reelskit.project.leftovers import Found
from reelskit.project.results_owner import claim
from reelskit.work_folder import MARKER, State, work_folder
from support import left_behind, link, touch

PROJECTS = Path("work/projects")
REEL = PROJECTS / "reel"
DAY_S = 86_400


class LeftoversCase(unittest.TestCase):
    def setUp(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.temp = root / "temp"
        self.temp.mkdir()
        (root / "repo").mkdir()
        self.enterContext(contextlib.chdir(root / "repo"))
        self.enterContext(mock.patch("tempfile.tempdir", str(self.temp)))

    def states(self, *others: Path) -> dict[Path, State]:
        return {item.path: item.state for item in self.find(*others).leftovers}

    def find(self, *others: Path) -> Found:
        return leftovers.find(PROJECTS, others)


class PlacesTests(LeftoversCase):
    def test_nothing_is_there(self) -> None:
        self.assertEqual(self.find(), Found((), (), None))

    def test_temp_folder_and_projects_are_searched(self) -> None:
        touch(REEL / "data/reel.json")
        stopped = [left_behind(self.temp), left_behind(REEL / "out", ".reels-1"), left_behind(REEL / ".cache/clips")]
        touch(self.temp / "other-program/film.mp4")
        touch(self.temp / "reels-notes.txt")
        old = touch(self.temp / "reels-render-2/film.mp4").parent
        cached = touch(REEL / ".cache/clips/reels-old/0/000001.jpg").parents[1]
        with work_folder() as used:
            found = self.states()
        unknown = dict.fromkeys([old, cached], State.NO_MARKER)
        self.assertEqual(found, dict.fromkeys(stopped, State.STOPPED) | {used: State.IN_USE} | unknown)

    def test_output_folder_of_reels_toml_is_searched(self) -> None:
        touch(REEL / "data/reel.json")
        touch(Path("reels.toml"), b"output = 'films'")
        touch(Path("films/reel/reel.mp4"), b"12345")
        stopped = left_behind(Path("films/reel"), ".reels-1")
        found = self.find()
        self.assertEqual([item.path for item in found.leftovers], [stopped])
        self.assertEqual((found.projects[0].results_bytes, found.projects[0].sources_bytes), (5, 1))

    def test_project_without_a_folder_for_its_results_does_not_stop_the_search(self) -> None:
        touch(REEL / "data/reel.json")
        touch(Path("reels.toml"), f"output = '{(REEL / 'films').as_posix()}'".encode())
        stopped = left_behind(REEL / ".cache/clips")
        found = self.find()
        self.assertEqual([item.path for item in found.leftovers], [stopped])
        self.assertEqual([project.name for project in found.projects], ["reel"])

    def test_results_of_another_project_are_not_shown_as_own(self) -> None:
        touch(REEL / "data/reel.json")
        touch(Path("shop/reel/data/reel.json"))
        touch(Path("reels.toml"), b"output = 'films'")
        claim(Path("films/reel"), Path("shop/reel"))
        touch(Path("films/reel/reel.preview.mp4"))
        stopped = left_behind(REEL / ".cache/clips")
        found = self.find()
        self.assertEqual([item.path for item in found.leftovers], [stopped])
        self.assertEqual((found.projects[0].results_bytes, found.projects[0].previews), (0, ()))

    def test_note_about_the_owner_of_a_results_folder_is_no_leftover(self) -> None:
        touch(REEL / "data/reel.json")
        touch(Path("reels.toml"), b"output = 'films'")
        touch(Path("films/reel/.reels-project.json"), b'{"project": "work/projects/reel"}')
        found = self.find(Path("films"), Path("films/reel"))
        self.assertEqual((found.leftovers, found.projects[0].previews), ((), ()))

    def test_folder_that_was_stopped_before_its_marker_is_only_counted(self) -> None:
        touch(REEL / "data/reel.json")
        empty = REEL / "out/.reels-1a2b3c4d"
        empty.mkdir(parents=True)
        self.assertEqual(self.states(), {empty: State.NO_MARKER})

    def test_other_folder_is_searched_when_it_is_named(self) -> None:
        stopped = left_behind(Path("films"), ".reels-1")
        left_behind(Path("films/deep"), ".reels-2")
        touch(Path("films/film.mp4"))
        self.assertEqual(self.states(), {})
        self.assertEqual(self.states(Path("films")), {stopped: State.STOPPED})
        self.assertEqual(self.states(stopped, Path("films").resolve()), {stopped.resolve(): State.STOPPED})

    def test_missing_folder_is_an_error(self) -> None:
        with self.assertRaisesRegex(FileNotFoundError, "^no such folder: films$"):
            self.states(Path("films"))

    def test_links_are_not_followed(self) -> None:
        touch(REEL / "data/reel.json", bytes(10))
        touch(left_behind(Path("elsewhere")) / "film.mp4", bytes(5000))
        link(REEL / "video", Path("elsewhere"))
        link(REEL / "circle", REEL)
        link(self.temp / "reels-render-1", Path("elsewhere/reels-render-1"))
        found = self.find()
        self.assertEqual((found.leftovers, found.projects[0].sources_bytes), ((), 10))


class SizeTests(LeftoversCase):
    def test_leftover_has_its_whole_size_and_its_newest_change(self) -> None:
        folder = left_behind(self.temp)
        marker = (folder / MARKER).stat().st_size
        for name, days in (("a.mp4", 9), ("deep/b.mp4", 3)):
            os.utime(touch(folder / name, bytes(1000)), (days * DAY_S, days * DAY_S))
        for path in (folder / MARKER, folder):
            os.utime(path, (0, 0))
        (item,) = self.find().leftovers
        self.assertEqual((item.bytes, item.changed_at), (2000 + marker, datetime.fromtimestamp(9 * DAY_S, UTC)))

    def test_project_is_split_into_sources_results_and_previews(self) -> None:
        touch(REEL / "data/reel.json", bytes(10))
        touch(REEL / "video/frames.png", bytes(20))
        for name in ("reel.mp4", "cover.png", "wave.mp4", "notes.loop.mp4", "frames.old.png"):
            touch(REEL / "out" / name, bytes(100))
        previews = ["reel.preview.mp4", "reel.preview.gif", "frames.png", "frames.4x5.png", "wave.png"]
        previews += ["frames.price-49.png", "frames.4x5.name-hat.0a1b2c.png", "frames.name.0a1b2c.png"]
        for name in previews:
            touch(REEL / "out" / name, bytes(3))
        touch(REEL / "out/reel.loop.mp4", MARK.encode())
        touch(REEL / "out/reel.mp4-flashing/1.png", bytes(4))
        touch(REEL / "out/reel.mp4-flashing/2.png", bytes(4))
        left_behind(REEL / "out", ".reels-1")
        touch(Path("work/assets/music/song.mp3"), bytes(7))
        found = self.find()
        (kept,) = found.projects
        self.assertEqual((kept.name, kept.sources_bytes, kept.results_bytes), ("reel", 30, 500))
        sizes = {item.path.name: item.bytes for item in kept.previews}
        self.assertEqual(sizes, dict.fromkeys(previews, 3) | {"reel.loop.mp4": len(MARK), "reel.mp4-flashing": 8})
        assert found.assets is not None
        self.assertEqual(found.assets.bytes, 7)

    def test_only_names_that_commands_write_are_previews(self) -> None:
        touch(REEL / "data/reel.json")
        own = ["wave-cover.png", "frames-final.png", "my.preview.final.mp4", "a.preview.mov", "client-flashing/raw.mov"]
        for name in (*own, "client.mp4", "old.mp4-flashing/flash-001.000s.jpg", "reel.softened.mp4"):
            touch(REEL / "out" / name)
        written = {"reel.preview.webp", "reel.preview.png", "client.mp4-flashing"}
        touch(REEL / "out/reel.preview.webp")
        touch(REEL / "out/reel.preview.png")
        touch(REEL / "out/client.mp4-flashing/flash-001.000s.jpg")
        self.assertEqual({item.path.name for item in self.find().projects[0].previews}, written)

    def test_version_that_shares_its_space_with_the_film_counts_once(self) -> None:
        touch(REEL / "data/reel.json", bytes(1))
        film = touch(REEL / "out/reel.mp4", bytes(100))
        try:
            os.link(film, film.with_name("reel-v01.mp4"))
        except OSError as error:
            self.skipTest(f"this disk has no hard links: {error}")
        self.assertEqual(self.find().projects[0].results_bytes, 100)


class DeleteTests(LeftoversCase):
    def test_cache_goes_with_its_last_folder(self) -> None:
        clips = REEL / ".cache/clips"
        first, second = left_behind(clips, "reels-1"), left_behind(clips, "reels-2")
        self.assertTrue(leftovers.delete(first))
        self.assertTrue(second.is_dir())
        self.assertTrue(leftovers.delete(second))
        self.assertEqual(list(REEL.iterdir()), [])

    def test_state_is_read_again(self) -> None:
        with work_folder() as used:
            self.assertFalse(leftovers.delete(used))
            self.assertTrue(used.is_dir())
        self.assertFalse(leftovers.delete(used))

    def test_folder_that_another_cleanup_took_is_no_error(self) -> None:
        folder = left_behind(self.temp)

        def faster(path: Path) -> None:
            (path / MARKER).unlink()
            path.rmdir()
            raise FileNotFoundError

        with mock.patch("reelskit.project.leftovers.remove", faster):
            self.assertFalse(leftovers.delete(folder))

    def test_file_that_another_program_holds_is_an_error(self) -> None:
        folder = left_behind(self.temp)
        held = mock.patch("reelskit.project.leftovers.remove", side_effect=PermissionError)
        with held, self.assertRaises(PermissionError):
            leftovers.delete(folder)


if __name__ == "__main__":
    unittest.main()
