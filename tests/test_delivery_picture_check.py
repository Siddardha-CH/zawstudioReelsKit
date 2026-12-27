import re
import subprocess
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from reelskit.delivery.picture_check import Part, allowed_parts, parse_parts, unexpected_parts
from reelskit.schema import SpecError
from reelskit.standards import MAX_BLACK_S, MAX_FROZEN_S, MAX_SILENT_S

HEADER = """Input #0, mov,mp4,m4a,3gp,3g2,mj2, from 'film.mp4':
  Metadata:
    title           : black_start:1 black_end:9
    encoder         : Lavf62.3.100
  Duration: 00:01:12.00, start: 0.000000, bitrate: 284 kb/s
  Stream #0:0[0x1](und): Video: h264 (High) (avc1 / 0x31637661), yuv420p(progressive), 360x640, 30 fps, 30 tbr
"""
FFMPEG_8_LOG = f"""{HEADER}Press [q] to stop, [?] for help
[silencedetect @ 00000171c66d6ec0] silence_start: -0.010667
[silencedetect @ 00000171c66d6ec0] silence_end: 2.218271 | silence_duration: 2.218271
[freezedetect @ 00000171c5fd1540] lavfi.freezedetect.freeze_start: 2
[freezedetect @ 00000171c5fd1540] lavfi.freezedetect.freeze_duration: 3.5
[freezedetect @ 00000171c5fd1540] lavfi.freezedetect.freeze_end: 5.5
[blackdetect @ 00000171c5dee200] black_start:6.5 black_end:7.533333 black_duration:1.033333
[silencedetect @ 00000171c66d6ec0] silence_start: 69.514833
[silencedetect @ 00000171c66d6ec0] silence_end: 72.010667 | silence_duration: 2.495833
[freezedetect @ 00000171c5fd1540] lavfi.freezedetect.freeze_start: 68
[out#0/null @ 00000171c4f282c0] video:49KiB audio:1126KiB subtitle:0KiB other streams:0KiB global headers:0KiB
"""
FFMPEG_9_LOG = re.sub(r"^\[(\w+detect) @", r"[Parsed_\1_7 @", FFMPEG_8_LOG, flags=re.MULTILINE)


class PartTests(unittest.TestCase):
    def test_limits_are_the_agreed_ones(self) -> None:
        self.assertEqual((MAX_BLACK_S, MAX_FROZEN_S, MAX_SILENT_S), (0.5, 3.0, 2.0))

    def test_part_is_shown_with_its_times(self) -> None:
        shown = [str(Part(kind, 12, 13.1)) for kind in ("black", "frozen", "silent")]
        times = "from 12.0 s to 13.1 s"
        self.assertEqual(shown, [f"black picture {times}", f"frozen picture {times}", f"silence {times}"])

    def test_allowed_parts_are_read_from_the_project(self) -> None:
        item = {"kind": "frozen", "start": 8, "end": 12.5}
        self.assertEqual(allowed_parts({"slug": "reel", "allowed_parts": [item]}), (Part("frozen", 8, 12.5),))
        self.assertEqual(allowed_parts({"slug": "reel"}), ())

    def test_every_wrong_allowed_part_is_named(self) -> None:
        good = {"kind": "black", "start": 0, "end": 1}
        with self.assertRaises(SpecError) as caught:
            allowed_parts({"allowed_parts": [good, good | {"kind": "loud"}, good | {"start": 1}, good | {"start": -1}]})
        order = "start must be 0 or more and lower than end"
        self.assertEqual(
            caught.exception.problems,
            [
                "reel.json: allowed_parts item 2: kind must be one of: black, frozen, silent",
                f"reel.json: allowed_parts item 3: {order}",
                f"reel.json: allowed_parts item 4: {order}",
            ],
        )


class ParseTests(unittest.TestCase):
    def test_every_kind_is_read_from_the_log_of_ffmpeg(self) -> None:
        expected = [
            Part("silent", 0, 2.2),
            Part("frozen", 2, 5.5),
            Part("black", 6.5, 7.5),
            Part("frozen", 68, 72),
            Part("silent", 69.5, 72),
        ]
        self.assertIn("[Parsed_blackdetect_7 @ 00000171c5dee200] black_start:6.5", FFMPEG_9_LOG)
        for version, log in (("8", FFMPEG_8_LOG), ("9", FFMPEG_9_LOG)):
            with self.subTest(version):
                self.assertEqual(parse_parts(log), expected)

    def test_film_without_such_parts_gives_nothing(self) -> None:
        self.assertEqual(parse_parts(HEADER), [])

    def test_silence_after_the_film_is_not_part_of_it(self) -> None:
        end = "[silencedetect @ 0] silence_end: 180 | silence_duration: 100\n"
        for start, expected in ((1.002667, [Part("silent", 1, 72)]), (69.9, [Part("silent", 69.9, 72)]), (70.1, [])):
            for seconds in (start, start + 0.01):
                with self.subTest(start=seconds):
                    log = f"{HEADER}[silencedetect @ 0] silence_start: {seconds}\n{end}"
                    self.assertEqual(parse_parts(log), expected)
        for start in (72, 72.006):
            self.assertEqual(parse_parts(f"{HEADER}[silencedetect @ 0] silence_start: {start}\n{end}"), [])

    def test_unknown_length_is_an_error(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "no film length"):
            parse_parts(HEADER.replace("00:01:12.00", "N/A"))


class UnexpectedPartsTests(unittest.TestCase):
    def find(self, log: str, *allowed: Part, code: int = 0) -> list[Part]:
        result = subprocess.CompletedProcess([], code, "", log)
        with mock.patch("subprocess.run", return_value=result) as self.run_ffmpeg:
            return unexpected_parts(Path("film.mp4"), allowed)

    def frozen(self, start: float, end: float, *allowed: tuple[float, float], **options: Any) -> list[Part]:
        log = f"{HEADER}[freezedetect @ 0] freeze_start: {start}\n[freezedetect @ 0] freeze_end: {end}\n"
        kind = options.get("kind", "frozen")
        return self.find(log, *(Part(kind, *times) for times in allowed))

    def test_one_call_looks_for_every_kind_with_its_limit(self) -> None:
        self.find(HEADER)
        self.run_ffmpeg.assert_called_once()
        command = " ".join(self.run_ffmpeg.call_args.args[0])
        for name, limit in (("blackdetect", "0.5"), ("freezedetect", "3.0"), ("silencedetect", "2.0")):
            self.assertRegex(command, rf"{name}=[^, ]*\bd={limit}\b")

    def test_allowed_part_is_quiet(self) -> None:
        part = [Part("frozen", 4, 9)]
        for allowed, expected in (
            ([], part),
            ([(4, 9)], []),
            ([(0, 60)], []),
            ([(4.2, 8.8)], []),
            ([(4.3, 9)], part),
            ([(4, 8.7)], part),
            ([(4, 6), (6.1, 9)], []),
            ([(6, 9), (4, 6)], []),
            ([(4, 6), (7, 9)], part),
        ):
            with self.subTest(allowed=allowed):
                self.assertEqual(self.frozen(4, 9, *allowed), expected)

    def test_another_kind_does_not_allow_a_part(self) -> None:
        self.assertEqual(self.frozen(4, 9, (0, 60), kind="black"), [Part("frozen", 4, 9)])

    def test_black_picture_is_not_reported_as_frozen_too(self) -> None:
        black = "[blackdetect @ 0] black_start:4 black_end:9.966667 black_duration:5.966667\n"
        still = "[freezedetect @ 0] lavfi.freezedetect.freeze_start: 4\n"
        log = HEADER.replace("01:12", "00:10") + black + still
        self.assertEqual(self.find(log), [Part("black", 4, 10)])
        self.assertEqual(self.find(log, Part("black", 4, 10)), [])
        self.assertEqual(self.find(log, Part("frozen", 4, 10)), [Part("black", 4, 10)])

    def test_failed_analysis_shows_the_end_of_the_log(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "^ffmpeg failed: moov atom not found$"):
            self.find("moov atom not found\n", code=1)
