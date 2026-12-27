import contextlib
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from collections.abc import Sequence
from pathlib import Path
from unittest import mock

from reelskit.motion import render
from reelskit.motion.render import FFMPEG, _segment_list
from reelskit.motion.spec import MotionSpec

FOLDER = "O'Neil zażółć gęślą"
PYTHON = getattr(sys, "_base_executable", sys.executable)
FAKE_FFMPEG = "import sys; sys.stdin.buffer.read(); open(sys.argv[-1], 'wb')"


class PartBorderTests(unittest.TestCase):
    def test_browser_draws_the_moment_before_a_part_that_follows_the_part_of_another_browser(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        spec = MotionSpec("film.html", 1.6, samples=2)
        first_moments: list[float] = []
        each_has_a_part = threading.Barrier(2, timeout=5)

        class Camera:
            def __init__(self, *_: object) -> None:
                self.drawn = False

            def expose(self, times: Sequence[float]) -> list[bytes]:
                if not self.drawn:
                    self.drawn = True
                    first_moments.append(times[0])
                    each_has_a_part.wait()
                return [b"frame"]

            def animations(self) -> None:
                return

            def close(self) -> None:
                return

        playwright = mock.Mock(sync_playwright=contextlib.nullcontext)
        with (
            mock.patch.dict(sys.modules, {"playwright": mock.Mock(), "playwright.sync_api": playwright}),
            mock.patch("asyncio.get_running_loop"),
            mock.patch.object(render, "serve", return_value=contextlib.nullcontext("http://127.0.0.1")),
            mock.patch.object(render, "Camera", Camera),
            mock.patch.object(render, "FFMPEG", [PYTHON, "-c", FAKE_FFMPEG]),
        ):
            render._capture(spec, range(48), root, root, 2, 1.0, root / "film.mp4")

        self.assertEqual(sorted(first_moments), [0.0, spec.sample_times(23)[-1]])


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
