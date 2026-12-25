import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from reelskit.motion.render import FFMPEG, _segment_list

FOLDER = "O'Neil zażółć gęślą"


class SegmentListTests(unittest.TestCase):
    def test_segments_are_listed_by_name_only(self) -> None:
        folder = Path(self.enterContext(tempfile.TemporaryDirectory())) / FOLDER
        folder.mkdir()
        listing = _segment_list(folder, [folder / "000000.mp4", folder / "000024.mp4"])
        self.assertEqual(listing.parent, folder)
        self.assertEqual(listing.read_text(encoding="utf-8"), "file '000000.mp4'\nfile '000024.mp4'\n")

    @unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
    def test_ffmpeg_joins_segments_in_a_folder_with_an_apostrophe_and_polish_letters(self) -> None:
        folder = Path(self.enterContext(tempfile.TemporaryDirectory())) / FOLDER
        folder.mkdir()
        segments = [folder / f"{start:06d}.mp4" for start in (0, 24)]
        for segment in segments:
            source = "color=black:size=64x64:rate=10:duration=0.2"
            subprocess.run([*FFMPEG, "-f", "lavfi", "-i", source, str(segment)], check=True, capture_output=True)
        joined = folder / "joined.mp4"
        command = [*FFMPEG, "-f", "concat", "-safe", "0", "-i", str(_segment_list(folder, segments))]
        result = subprocess.run([*command, "-c", "copy", str(joined)], capture_output=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", "replace"))
        self.assertGreater(joined.stat().st_size, 0)
