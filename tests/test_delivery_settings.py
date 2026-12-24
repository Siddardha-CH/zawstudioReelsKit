import json
import shutil
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from reelskit.delivery.encoding import video_arguments
from reelskit.delivery.profiles import PLATFORMS, QUALITIES, SIZES
from reelskit.delivery.settings import Choice, Settings, resolve
from reelskit.project.scaffold import scaffold
from support import touch


class ProjectCase(unittest.TestCase):
    def setUp(self) -> None:
        self.project = scaffold(Path(self.enterContext(tempfile.TemporaryDirectory())), "reel")

    def write(self, name: str, **values: Any) -> None:
        path = self.project / "data" / name
        current = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        path.write_text(json.dumps(current | values), encoding="utf-8")

    def resolve(self, **choice: Any) -> Settings:
        return resolve(self.project, Choice(**choice))


class ResolveTests(ProjectCase):
    def test_each_source_wins_over_the_next_one(self) -> None:
        self.write("reel.json", content="sport")
        self.assertEqual((self.resolve().fps, self.resolve().fps_source), (60, "recommended"))
        self.write("reel.json", fps=50)
        self.assertEqual((self.resolve().fps, self.resolve().fps_source), (50, "set in reel.json"))
        self.write("motion.json", fps=30)
        self.assertEqual((self.resolve().fps, self.resolve().fps_source), (30, "set in motion.json"))
        self.assertEqual((self.resolve(fps=60).fps, self.resolve(fps=60).fps_source), (60, "your choice"))

    def test_draft_is_small_unless_a_size_is_chosen(self) -> None:
        self.write("reel.json", resolution="4k")
        self.assertEqual(self.resolve().size.name, "4k")
        self.assertEqual(self.resolve(quality="draft").size.name, "720p")
        self.assertEqual(self.resolve(quality="draft", size="1080p").size.name, "1080p")

    def test_footage_is_not_read_when_everything_is_set(self) -> None:
        touch(self.project / "video" / "broken.mp4")
        with mock.patch("reelskit.delivery.settings.scan") as scan:
            self.assertEqual(self.resolve(fps=30, size="1080p").fps, 30)
        scan.assert_not_called()

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "needs ffmpeg and ffprobe")
    def test_damaged_clip_is_named_and_the_recommendation_goes_on(self) -> None:
        touch(self.project / "video" / "broken.mp4", b"not a video")
        settings = self.resolve()
        self.assertEqual(settings.fps_source, "recommended")
        self.assertEqual(len(settings.skipped), 1)
        self.assertIn("video/broken.mp4", settings.skipped[0])

    def test_unknown_values_are_refused(self) -> None:
        self.write("reel.json", platform="radio")
        with self.assertRaisesRegex(ValueError, "unknown platform 'radio'"):
            self.resolve()


class EncodingTests(unittest.TestCase):
    def test_keyframes_follow_the_frame_rate(self) -> None:
        arguments = " ".join(video_arguments(60, SIZES["1080p"], QUALITIES["standard"]))
        for part in ("-crf 16", "-maxrate 25M -bufsize 50M", "-g 120", "-r 60"):
            self.assertIn(part, arguments)

    def test_sizes_over_the_platform_limits_are_reported(self) -> None:
        self.assertEqual(PLATFORMS["instagram"].conflicts(SIZES["1080p"]), [])
        self.assertEqual(len(PLATFORMS["instagram"].conflicts(SIZES["4k"])), 2)
        self.assertEqual(PLATFORMS["youtube"].conflicts(SIZES["4k"]), [])


if __name__ == "__main__":
    unittest.main()
