import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from reelskit.delivery.profiles import QUALITIES, SIZES
from reelskit.delivery.resize import build_command, resize
from support import touch


class ResizeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.film = touch(self.folder / "big.mp4")
        self.out = touch(self.folder / "small.mp4", b"old")
        self.enterContext(mock.patch("reelskit.delivery.resize.require_ffmpeg"))

    def test_picture_gets_the_new_size_and_the_sound_is_copied(self) -> None:
        command = build_command(self.film, self.out, 30, SIZES["720p"], QUALITIES["standard"])
        self.assertRegex(command[command.index("-vf") + 1], "^scale=720:1280:.*flags=lanczos")
        self.assertEqual(command[command.index("-c:a") + 1], "copy")
        self.assertEqual(command[command.index("-i") + 1], str(self.film))
        self.assertEqual(command[-1], str(self.out))

    def test_failure_keeps_the_old_film_and_leaves_no_other_file(self) -> None:
        def fail(command: list[str], **_: object) -> subprocess.CompletedProcess[bytes]:
            touch(Path(command[-1]), b"half")
            return subprocess.CompletedProcess(command, 1, stderr=b"Conversion failed")

        with (
            mock.patch("reelskit.delivery.resize.subprocess.run", side_effect=fail),
            self.assertRaisesRegex(RuntimeError, "ffmpeg failed: Conversion failed"),
        ):
            resize(self.film, self.out, 30, SIZES["720p"], QUALITIES["standard"])
        self.assertEqual({file.name for file in self.folder.iterdir()}, {"big.mp4", "small.mp4"})
        self.assertEqual(self.out.read_bytes(), b"old")


if __name__ == "__main__":
    unittest.main()
