import unittest
from unittest import mock

from reelskit.delivery.runner import run_ffmpeg


class RunnerTests(unittest.TestCase):
    def test_missing_ffmpeg_is_explained(self) -> None:
        with (
            mock.patch("reelskit.delivery.runner.shutil.which", return_value=None),
            self.assertRaisesRegex(RuntimeError, "ffmpeg was not found in PATH. Install it"),
        ):
            run_ffmpeg("-version")


if __name__ == "__main__":
    unittest.main()
