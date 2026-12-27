import subprocess
import unittest
from subprocess import CompletedProcess
from unittest import mock

from reelskit.film import libplacebo


class LibplaceboTests(unittest.TestCase):
    def setUp(self) -> None:
        self.ffmpeg = self.enterContext(mock.patch("subprocess.run", return_value=CompletedProcess([], 0)))
        libplacebo.is_usable.cache_clear()
        self.addCleanup(libplacebo.is_usable.cache_clear)

    def test_one_real_conversion_decides(self) -> None:
        self.assertTrue(libplacebo.is_usable())
        self.assertTrue(libplacebo.is_usable())
        command = self.ffmpeg.call_args.args[0]
        self.assertIn(",".join(libplacebo.to_bt709()), command[command.index("-vf") + 1])
        self.ffmpeg.assert_called_once()

    def test_missing_filter_driver_or_program_leaves_it_out(self) -> None:
        self.ffmpeg.side_effect = [
            CompletedProcess([], 1),
            FileNotFoundError(),
            subprocess.TimeoutExpired("ffmpeg", libplacebo.CHECK_S),
        ]
        for problem in ("filter or driver", "program", "answer"):
            with self.subTest(missing=problem):
                libplacebo.is_usable.cache_clear()
                self.assertFalse(libplacebo.is_usable())

    def test_result_does_not_depend_on_the_metadata_or_on_earlier_frames(self) -> None:
        filters = libplacebo.to_bt709()
        self.assertEqual(filters[0], "sidedata=mode=delete")
        self.assertIn("peak_detect=0", filters[-1])


if __name__ == "__main__":
    unittest.main()
