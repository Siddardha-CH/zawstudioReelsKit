import _thread
import os
import re
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from reelskit.work_folder import MARKER, State, _create, remove, shielded, state, work_folder
from support import ROOT, left_behind, link, touch

HOLD = """
import os, sys
from pathlib import Path
from reelskit.work_folder import work_folder
with work_folder(parent=Path(sys.argv[1])) as folder:
    (folder / "film.mp4").write_bytes(b"half")
    print(os.getpid(), folder, flush=True)
    sys.stdin.read()
"""
OWN_TEMP_FOLDER = re.compile(r"\b(TemporaryDirectory|mkdtemp)\b")


class WorkFolderCase(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(mock.patch("tempfile.tempdir", str(self.root)))
        self.enterContext(mock.patch("reelskit.work_folder.REMOVE_ATTEMPTS", 3))


class LifeTests(WorkFolderCase):
    def test_folder_exists_only_during_the_work(self) -> None:
        for parent in (None, self.root):
            with self.subTest(parent=parent):
                with work_folder("reels-mix-", parent) as folder:
                    self.assertEqual((folder.parent, folder.name[:10]), (self.root, "reels-mix-"))
                    touch(folder / "deep/part.wav")
                self.assertEqual(list(self.root.iterdir()), [])

    def test_error_and_stop_remove_the_folder(self) -> None:
        for problem in (ValueError, KeyboardInterrupt, SystemExit):
            with self.subTest(problem.__name__):
                with self.assertRaises(problem), work_folder() as folder:
                    touch(folder / "part.wav")
                    raise problem
                self.assertEqual(list(self.root.iterdir()), [])

    def test_stop_right_after_the_folder_was_made_removes_it(self) -> None:
        def create(prefix: str, parent: Path | None) -> Path:
            folder = _create(prefix, parent)
            _thread.interrupt_main()
            return folder

        for parent in (None, self.root):
            with self.subTest(parent=parent), mock.patch("reelskit.work_folder._create", create):
                with self.assertRaises(KeyboardInterrupt), work_folder(parent=parent):
                    self.fail("the work began")
                self.assertEqual(list(self.root.iterdir()), [])

    def test_file_that_stays_open_does_not_hide_the_reason(self) -> None:
        busy = mock.patch("reelskit.work_folder.remove", side_effect=PermissionError)
        with self.assertRaises(ZeroDivisionError), busy, work_folder() as folder:
            raise ZeroDivisionError
        self.assertEqual(state(folder), State.STOPPED)

    def test_marker_goes_last(self) -> None:
        """A cleanup that is interrupted halfway leaves a folder that the next one still recognizes."""
        folder = left_behind(self.root)
        touch(folder / "part.wav")
        with mock.patch.object(Path, "unlink", autospec=True) as unlink, self.assertRaises(OSError):
            remove(folder)
        self.assertEqual([call.args[0].name for call in unlink.mock_calls], ["part.wav", MARKER])

    def test_linked_folder_stays(self) -> None:
        kept = touch(self.root / "assets/song.mp3")
        with work_folder() as folder:
            link(folder / "work", kept.parent)
            link(folder / "deep/work", kept.parent)
        self.assertFalse(folder.exists())
        self.assertTrue(kept.is_file())

    def test_interrupt_waits_for_the_end_of_a_cleanup(self) -> None:
        steps = []
        previous = signal.getsignal(signal.SIGINT)
        with self.assertRaises(KeyboardInterrupt), shielded():
            _thread.interrupt_main()
            steps.append("cleaned")
        self.assertEqual((steps, signal.getsignal(signal.SIGINT)), (["cleaned"], previous))


class StateTests(WorkFolderCase):
    def test_folder_is_in_use_until_its_process_ends(self) -> None:
        """The marker of a process that is ended by force stays, but the system frees its lock."""
        command = [sys.executable, "-c", HOLD, str(self.root)]
        with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as process:
            assert process.stdout is not None
            number, _, name = process.stdout.readline().strip().partition(" ")
            folder = Path(name)
            during = state(folder)
            os.kill(int(number), getattr(signal, "SIGKILL", signal.SIGTERM))
        self.assertEqual((during, state(folder)), (State.IN_USE, State.STOPPED))
        self.assertEqual((folder / "film.mp4").read_bytes(), b"half")

    def test_own_folder_is_in_use(self) -> None:
        with work_folder() as folder:
            self.assertEqual(state(folder), State.IN_USE)

    def test_folder_with_the_same_name_only_is_left_alone(self) -> None:
        touch(self.root / "reels-render-1/film.mp4")
        self.assertEqual(state(self.root / "reels-render-1"), State.NO_MARKER)
        self.assertEqual(state(self.root / "nothing"), State.NO_MARKER)

    def test_marker_must_name_its_own_folder(self) -> None:
        folder = left_behind(self.root)
        text = (folder / MARKER).read_bytes()
        self.assertEqual(state(folder), State.STOPPED)
        no_computer = text[: text.rindex(b"computer ") + len(b"computer ")] + b"\n"
        other_folder = text.replace(folder.name.encode(), b"reels-other")
        for content in (b"", b"temporary", text + b"more", no_computer, other_folder):
            with self.subTest(content):
                touch(folder / MARKER, content)
                self.assertEqual(state(folder), State.NO_MARKER)

    def test_folder_of_another_computer_is_never_a_stopped_one(self) -> None:
        """A shared disk or a synchronized folder brings the marker to this computer, but not its lock."""
        folder = left_behind(self.root)
        for change in (mock.patch("socket.gethostname", return_value="other"), mock.patch("sys.platform", "other")):
            with self.subTest(change), change:
                self.assertEqual(state(folder), State.OTHER_COMPUTER)
        self.assertEqual(state(folder), State.STOPPED)

    def test_marker_text_stays_the_same_in_every_version(self) -> None:
        with mock.patch("socket.gethostname", return_value="studio"), mock.patch("sys.platform", "linux"):
            text = (left_behind(self.root, "reels-1") / MARKER).read_text(encoding="utf-8")
        expected = "reels-1 is a temporary folder of reels, and `reels clean --yes` deletes it on the computer studio"
        self.assertEqual(text, f"{expected} (linux)\n")

    def test_renamed_folder_is_kept(self) -> None:
        kept = left_behind(self.root).rename(self.root / "rescued film")
        self.assertEqual(state(kept), State.NO_MARKER)

    def test_marker_that_is_a_folder_is_not_one(self) -> None:
        touch(self.root / "reels-1" / MARKER / "file")
        self.assertEqual(state(self.root / "reels-1"), State.NO_MARKER)

    def test_link_is_never_a_work_folder(self) -> None:
        folder = left_behind(self.root / "deep", "reels-1")
        link(self.root / "reels-1", folder)
        self.assertEqual(state(folder), State.STOPPED)
        self.assertEqual(state(self.root / "reels-1"), State.NO_MARKER)

    @unittest.skipIf(sys.platform == "win32", "Windows gives every user an own temp folder")
    def test_folder_of_another_user_is_left_alone(self) -> None:
        folder = left_behind(self.root)
        with mock.patch.object(os, "getuid", return_value=folder.stat().st_uid + 1):
            self.assertEqual(state(folder), State.NO_MARKER)

    def test_disk_without_locks_never_gives_a_stopped_folder(self) -> None:
        with mock.patch("reelskit.work_folder.lock", side_effect=OSError), work_folder() as folder:
            self.assertEqual((folder / MARKER).read_bytes(), b"")
            self.assertEqual(state(folder), State.NO_MARKER)


class SourceTests(unittest.TestCase):
    def test_every_command_uses_the_folder_with_a_marker(self) -> None:
        """A folder without a marker would stay on the disk for ever, because nobody could tell if it is safe."""
        source = ROOT / "src/reelskit"
        found = [path.name for path in source.rglob("*.py") if OWN_TEMP_FOLDER.search(path.read_text("utf-8"))]
        self.assertEqual(found, ["work_folder.py"])


if __name__ == "__main__":
    unittest.main()
