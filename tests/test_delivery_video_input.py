import unittest
from pathlib import Path

from reelskit.delivery.video_input import CONTAINERS, video_input


class VideoInputTests(unittest.TestCase):
    def test_limits_stand_before_the_file_that_they_apply_to(self) -> None:
        arguments = video_input(Path("clip.mp4"))
        self.assertEqual(arguments[-2:], ["-i", "clip.mp4"])
        options = dict(zip(arguments[:-2:2], arguments[1:-2:2], strict=True))
        self.assertEqual(options, {"-format_whitelist": ",".join(CONTAINERS), "-protocol_whitelist": "file"})

    def test_formats_that_open_other_files_are_not_accepted(self) -> None:
        self.assertLessEqual({"mov", "matroska", "webm", "avi"}, set(CONTAINERS))
        lists = {"hls", "applehttp", "dash", "concat", "concatf", "sdp", "rtsp", "image2", "imf", "avisynth", "vobsub"}
        self.assertEqual(lists & set(CONTAINERS), set())


if __name__ == "__main__":
    unittest.main()
