import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from reelskit.delivery.footage import measure_motion, scan


def timeline(fps: int, changes: list[float]) -> list[tuple[float, float]]:
    return [(index / fps, change) for index, change in enumerate(changes)]


class MotionTests(unittest.TestCase):
    def measure(self, changes: list[float]) -> int | None:
        rate = measure_motion(timeline(60, changes))
        return None if rate is None else round(rate)

    def test_real_and_repeated_frames_are_told_apart(self) -> None:
        self.assertEqual(self.measure([4.0] * 60), 60)
        self.assertEqual(self.measure([0.1, 4.0] * 30), 30)
        self.assertEqual(self.measure([0.0, 4.0, 0.0, 0.0, 4.0] * 12), 24)

    def test_slow_parts_and_pauses_do_not_lower_the_rate(self) -> None:
        self.assertAlmostEqual(self.measure([9.0] * 30 + [0.5] * 30) or 0, 60, delta=2)
        self.assertEqual(self.measure([4.0] * 20 + [0.0] * 60 + [4.0] * 20), 60)

    def test_still_picture_has_no_rate(self) -> None:
        self.assertIsNone(self.measure([0.0] * 60))


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "needs ffmpeg and ffprobe")
class ScanTests(unittest.TestCase):
    def test_fake_60_fps_is_exposed(self) -> None:
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for name, filters in (("fake.mp4", "fps=60"), ("real.mp4", "null")):
            source = f"testsrc2=size=320x180:rate={30 if name == 'fake.mp4' else 60}:duration=1"
            command = ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", source, "-vf", filters, str(folder / name)]
            subprocess.run(command, check=True)
        fake, real = scan(folder)
        self.assertEqual((fake.fps, round(fake.real_fps), fake.repeats_frames), (60, 30, True))
        self.assertEqual((real.fps, round(real.real_fps), real.repeats_frames), (60, 60, False))
        self.assertEqual((real.width, real.height, real.reel_width), (320, 180, 101))

    def test_damaged_clip_is_left_out_with_its_name(self) -> None:
        folder = Path(self.enterContext(tempfile.TemporaryDirectory())) / "video"
        folder.mkdir()
        source = "testsrc2=size=320x180:rate=30:duration=1"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", source, str(folder / "good.mp4")], check=True)
        (folder / "broken.mp4").write_text("not a video", encoding="utf-8")
        skipped: list[str] = []
        clips = scan(folder, skipped)
        self.assertEqual([clip.name for clip in clips], ["good.mp4"])
        self.assertEqual(len(skipped), 1)
        self.assertIn("video/broken.mp4 could not be read", skipped[0])
        self.assertEqual([clip.name for clip in scan(folder)], ["good.mp4"])

    def test_folder_without_recordings_is_empty(self) -> None:
        self.assertEqual(scan(Path(self.enterContext(tempfile.TemporaryDirectory()))), [])


if __name__ == "__main__":
    unittest.main()
