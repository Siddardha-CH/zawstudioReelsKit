import contextlib
import io
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from reelskit.cli.app import main
from reelskit.work_folder import MARKER, work_folder
from support import left_behind, touch

REEL = Path("work/projects/reel")
DAY_S = 86_400


class CleanCommandTests(unittest.TestCase):
    def setUp(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.temp = root / "temp"
        self.temp.mkdir()
        (root / "repo").mkdir()
        self.enterContext(contextlib.chdir(root / "repo"))
        self.enterContext(mock.patch("tempfile.tempdir", str(self.temp)))

    def clean(self, *arguments: str) -> tuple[int, str, str]:
        output, errors = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            code = main(["clean", *arguments])
        return code, output.getvalue(), errors.getvalue()

    def data(self, *arguments: str) -> dict[str, Any]:
        code, output, _ = self.clean(*arguments, "--json")
        self.assertEqual(code, 0, output)
        data: dict[str, Any] = json.loads(output)["data"]
        return data

    def stopped(self, parent: Path, name: str = "reels-render-1", size: int = 0, days: int = 0) -> Path:
        folder = left_behind(parent, name)
        marker = (folder / MARKER).stat().st_size
        touch(folder / "film.mp4", bytes(max(0, size - marker)))
        changed = time.time() - days * DAY_S - 60
        for path in (folder / MARKER, folder / "film.mp4", folder):
            os.utime(path, (changed, changed))
        return folder

    def test_list_shows_sizes_and_deletes_nothing(self) -> None:
        touch(REEL / "data/reel.json")
        small = self.stopped(self.temp, "reels-cover-1", 1500, days=3)
        large = self.stopped(REEL / "out", ".reels-1", 2_000_000)
        code, output, errors = self.clean()
        self.assertEqual((code, errors), (0, ""))
        lines = output.splitlines()
        self.assertRegex(lines[2], r"^2\.0 MB +1 min ago +stopped +\S+\.reels-1$")
        self.assertRegex(lines[3], r"^1\.5 kB +3 days ago +stopped +\S+reels-cover-1$")
        self.assertEqual(lines[4], "Left behind by stopped commands: 2 folders, 2.0 MB.")
        self.assertTrue(lines[-1].startswith("Nothing is deleted yet."))
        self.assertTrue(lines[-1].endswith("(2 folders, 2.0 MB): `reels clean --yes`"), lines[-1])
        self.assertTrue(small.is_dir() and large.is_dir())

    def test_yes_shows_the_total_before_it_deletes_the_stopped_folders(self) -> None:
        folder = self.stopped(self.temp, size=1500)
        kept = touch(self.temp / "reels-render-2/film.mp4")
        film = touch(REEL / "out/reel.mp4")
        with work_folder() as used:
            code, output, _ = self.clean("--yes")
            self.assertTrue(used.is_dir())
        self.assertEqual(code, 0)
        self.assertLess(output.index("1 folder, 1.5 kB."), output.index("[OK] deleted 1 folder, 1.5 kB"))
        self.assertIn("In use by a running command, so they stay: 1 folder,", output)
        self.assertIn(f"Without a valid marker, so they stay: 1 folder, 1 B, in {self.temp}.", output)
        self.assertEqual((folder.exists(), kept.is_file(), film.is_file()), (False, True, True))

    def test_folder_of_a_running_command_is_nothing_to_delete(self) -> None:
        with work_folder():
            for arguments in ((), ("--yes",)):
                output = self.clean(*arguments)[1]
                self.assertTrue(output.endswith("\nThere is nothing to delete.\n"), output)

    def test_folder_of_another_computer_stays(self) -> None:
        with mock.patch("socket.gethostname", return_value="secret-name"):
            folder = self.stopped(REEL / "out", ".reels-1", 1500)
        touch(REEL / "data/reel.json")
        code, output, _ = self.clean("--yes")
        self.assertEqual((code, folder.is_dir()), (0, True))
        self.assertRegex(output, r"1\.5 kB +1 min ago +other computer +\S+\.reels-1\n")
        self.assertIn("\nMade on another computer, so they stay: 1 folder, 1.5 kB.\n", output)
        self.assertTrue(output.endswith("\nThere is nothing to delete.\n"), output)
        self.assertNotIn("secret-name", output)

    def test_only_old_folders_are_deleted(self) -> None:
        old, new = self.stopped(self.temp, "reels-1", days=8), self.stopped(self.temp, "reels-2", days=6)
        self.assertIn("`reels clean --older-than 7d --yes`", self.clean("--older-than", "7d")[1])
        self.assertIn("[OK] deleted 1 folder", self.clean("--older-than", "1w", "--yes")[1])
        self.assertEqual((old.exists(), new.exists()), (False, True))
        self.assertIn("There is nothing to delete.", self.clean("--older-than", "7d")[1])

    def test_wrong_age_is_explained(self) -> None:
        for text in ("7", "0d", "-1d", "7 days", "1.5d", "99999w", "d", "٣d"):
            with self.subTest(text), self.assertRaises(SystemExit) as stop:
                self.clean(f"--older-than={text}")
            self.assertEqual(stop.exception.code, 2)

    def test_same_folders_are_in_the_command_with_yes(self) -> None:
        folder = self.stopped(Path("my films"), ".reels-1")
        output = self.clean("my films", "--projects-root", "other")[1]
        self.assertIn('`reels clean "my films" --projects-root other --yes`', output)
        self.assertEqual(self.clean("my films", "--yes")[0], 0)
        self.assertFalse(folder.exists())

    def test_folder_that_another_program_holds_is_named(self) -> None:
        first, second = self.stopped(self.temp, "reels-1", 1000), self.stopped(self.temp, "reels-2", 2000)
        remove = "reelskit.project.leftovers.remove"
        busy = [PermissionError(13, "it is used by another program"), None]
        with mock.patch(remove, side_effect=busy):
            code, output, errors = self.clean("--yes")
        self.assertEqual((code, errors), (1, f"[FAIL] cannot delete {second}: it is used by another program\n"))
        self.assertIn("[OK] deleted 1 folder, 1.0 kB", output)
        self.assertTrue(first.is_dir())
        with mock.patch(remove, side_effect=busy[0]):
            self.assertNotIn("[OK]", self.clean("--yes")[1])

    def test_projects_and_previews_are_only_shown(self) -> None:
        touch(REEL / "data/reel.json", bytes(1100))
        touch(REEL / "out/reel.mp4", bytes(2200))
        for number in range(12):
            touch(REEL / f"out/part-{number}.preview.mp4", bytes(3000 + number))
        touch(Path("work/assets/song.mp3"), bytes(5500))
        output = self.clean("--yes")[1]
        self.assertRegex(output, r"\nreel +1\.1 kB +2\.2 kB +36\.1 kB\n")
        self.assertRegex(output, r"\nwork/assets +5\.5 kB +- +-\n")
        self.assertEqual((output.count(".preview.mp4"), "... and 2 more" in output), (10, True))
        self.assertEqual(len(list((REEL / "out").iterdir())), 13)
        self.assertIn("\nFiles that look like previews. Look at them before you delete them:\n", output)
        self.assertNotIn("look like previews", self.clean("--older-than", "1h")[1])

    def test_json_names_every_folder(self) -> None:
        folder = self.stopped(self.temp, size=1500)
        with work_folder() as used:
            before, after = self.data(), self.data("--yes")
        states = {item["path"]: item["state"] for item in before["leftovers"]}
        self.assertEqual(states, {str(folder): "stopped", str(used): "in use"})
        self.assertEqual((before["deleted"], before["deleted_bytes"]), ([], 0))
        self.assertEqual((after["deleted"], after["deleted_bytes"]), ([str(folder)], 1500))
        self.assertEqual((after["projects"], after["assets"]), ([], None))


if __name__ == "__main__":
    unittest.main()
