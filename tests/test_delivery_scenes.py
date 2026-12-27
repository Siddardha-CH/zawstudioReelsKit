import re
import subprocess
import sys
import unittest
from collections.abc import Iterator
from fractions import Fraction
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any
from unittest import mock

from reelskit.delivery import scenes
from reelskit.delivery.recording import Recording
from reelskit.delivery.scenes import find_cuts, find_cuts_with_scenedetect, split
from reelskit.film.clips import Source
from reelskit.standards import MIN_SCENE_S

TALK = Recording(Source(Path("talk.mp4"), (720, 1280), 10.2, has_sound=True), (720, 1280), Fraction(30), 2)
PRINTED = """frame:0    pts:0       pts_time:0
lavfi.scd.mafd=0.000
lavfi.scd.score=0.000
frame:60   pts:2000000 pts_time:2
lavfi.scd.mafd=41.200
lavfi.scd.score=40.900
lavfi.scd.time=2
frame:18075 pts:602533333 pts_time:602.533
lavfi.scd.score=33.100
lavfi.scd.time=602.533
"""


class CutTests(unittest.TestCase):
    def test_times_of_cuts_are_exact_in_a_long_recording(self) -> None:
        commands: list[list[str]] = []

        def lines(command: list[str]) -> Iterator[str]:
            commands.append(command)
            return iter(PRINTED.splitlines(keepends=True))

        with mock.patch.object(scenes, "_lines", lines):
            self.assertEqual(find_cuts(TALK, 12.5), [2.0, 602.533333])
        self.assertIn("scdet=threshold=12.5,", commands[0][commands[0].index("-vf") + 1])
        self.assertEqual(commands[0][-3:], ["-f", "null", "-"])

    def test_scenes_follow_each_other_without_a_gap(self) -> None:
        self.assertEqual(split([], 10), [(0, 10)])
        parts = split([2.0, 4.5, 5.7, 8.7], 10.2)
        self.assertEqual(parts, [(0, 2), (2, 4.5), (4.5, 5.7), (5.7, 8.7), (8.7, 10.2)])
        self.assertEqual(len(split([1, 2, 3, 4, 5], 6)), 6)

    def test_short_part_belongs_to_the_scene_before_it(self) -> None:
        self.assertEqual(MIN_SCENE_S, 0.5)
        self.assertEqual(split([0.2, 2, 2.1, 2.4, 2.5, 9.8], 10), [(0, 2), (2, 2.5), (2.5, 10)])
        self.assertEqual(split([0.01], 0.033), [(0, 0.033)])


class ProgramTests(unittest.TestCase):
    """Python stands for ffmpeg, so the test needs no other program."""

    def lines(self, code: str) -> Iterator[str]:
        return scenes._lines([sys.executable, "-c", code])

    def test_output_is_read_while_the_program_works(self) -> None:
        self.assertEqual(list(self.lines("print('one'); print('two')")), ["one\n", "two\n"])

    def test_failed_program_gives_its_last_line_as_the_reason(self) -> None:
        for code, reason in (("raise SystemExit('first\\nno picture')", "no picture"), ("exit(3)", "without a reason")):
            with self.assertRaisesRegex(ValueError, f"^ffmpeg cannot read its pictures, {reason}$"):
                list(self.lines(code))

    def test_program_is_stopped_when_nobody_reads_on(self) -> None:
        started: list[subprocess.Popen[str]] = []
        real = subprocess.Popen

        def start(*arguments: Any, **options: Any) -> subprocess.Popen[str]:
            started.append(real(*arguments, **options))
            return started[-1]

        with mock.patch.object(subprocess, "Popen", start):
            lines = self.lines("import time; print('one', flush=True); time.sleep(60)")
            self.assertEqual(next(lines), "one\n")
            assert isinstance(lines, Iterator) and hasattr(lines, "close")
            lines.close()
        self.assertIsNotNone(started[0].poll())


class SceneDetectTests(unittest.TestCase):
    """A stand-in with the interface of PySceneDetect 0.7. It counts from the first picture, as the package does."""

    def use(self, *starts: float, delay: float = 0) -> Any:
        package: Any = ModuleType("scenedetect")
        package.AdaptiveDetector = mock.Mock()
        package.VideoOpenFailure = type("VideoOpenFailure", (Exception,), {})
        moments = [SimpleNamespace(seconds=second) for second in starts]
        package.detect = mock.Mock(return_value=[(moment, None) for moment in moments])
        self.enterContext(mock.patch.dict(sys.modules, {"scenedetect": package}))
        answer = f'{{"streams": [{{"start_time": "{1 + delay}"}}], "format": {{"start_time": "1.0"}}}}'
        probed = subprocess.CompletedProcess([], 0, answer.encode(), b"")
        self.enterContext(mock.patch.object(subprocess, "run", return_value=probed))
        return package

    def test_first_scene_starts_the_recording_and_makes_no_cut(self) -> None:
        self.use(0, 2, 4.5)
        self.assertEqual(find_cuts_with_scenedetect(TALK), [2, 4.5])

    def test_recording_without_a_cut_has_none(self) -> None:
        self.use(0)
        self.assertEqual(find_cuts_with_scenedetect(TALK), [])

    def test_cuts_are_moved_when_the_picture_starts_after_the_sound(self) -> None:
        self.use(0, 2, delay=0.25)
        self.assertEqual(find_cuts_with_scenedetect(TALK), [2.25])

    def test_missing_package_names_the_command_that_installs_it(self) -> None:
        with mock.patch.dict(sys.modules, {"scenedetect": None}):
            command = re.escape('python -m pip install "zawstudioReelsKit[scenes]"')
            with self.assertRaisesRegex(RuntimeError, rf"^missing package: scenedetect\. Run: ({command}|.*scenes.*)$"):
                find_cuts_with_scenedetect(TALK)

    def test_file_that_the_package_cannot_open_is_a_readable_error(self) -> None:
        package = self.use()
        package.detect.side_effect = package.VideoOpenFailure("cv2")
        with self.assertRaisesRegex(ValueError, "try again with --detector ffmpeg$"):
            find_cuts_with_scenedetect(TALK)


if __name__ == "__main__":
    unittest.main()
