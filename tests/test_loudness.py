import math
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from reelskit.sound.loudness import (
    Loudness,
    NoSoundTrackError,
    analyse,
    parse_ebur128_summary,
    parse_loudnorm_output,
    within_target,
)

FFMPEG_OUTPUT = """
[Parsed_loudnorm_0 @ 0x1]
{
    "input_i" : "-14.32",
    "input_tp" : "-3.10",
    "input_lra" : "4.00",
    "input_thresh" : "-24.60",
    "target_offset" : "0.10"
}
"""
EBUR128_SUMMARY = """
[Parsed_ebur128_0 @ 0x1] Summary:

  Integrated loudness:
    I:         -10.3 LUFS
    Threshold: -20.6 LUFS
"""


class LoudnessTests(unittest.TestCase):
    def test_integrated_loudness_is_parsed(self) -> None:
        self.assertEqual(parse_loudnorm_output(FFMPEG_OUTPUT), Loudness(-14.32, -3.1, 4, -24.6, 0.1))

    def test_silence_is_minus_infinity(self) -> None:
        silent = FFMPEG_OUTPUT.replace("-14.32", "-inf")
        self.assertEqual(parse_loudnorm_output(silent).integrated, -math.inf)

    def test_output_without_a_result_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            parse_loudnorm_output("no data")

    def test_sound_is_levelled_with_the_same_measurement_as_the_check_of_a_film(self) -> None:
        song = Path(self.enterContext(tempfile.TemporaryDirectory())) / "song.wav"
        song.write_bytes(b"x")
        self.enterContext(mock.patch("reelskit.sound.loudness.shutil.which", return_value="ffmpeg"))
        run = self.enterContext(mock.patch("reelskit.sound.loudness.subprocess.run"))
        run.return_value = subprocess.CompletedProcess([], 0, "", EBUR128_SUMMARY + FFMPEG_OUTPUT)
        self.assertEqual(analyse(song, "volume=0.5", target=-16), Loudness(-10.3, -3.1, 4, -24.6, 0.1))
        chain = "volume=0.5,ebur128=framelog=quiet,loudnorm=I=-16:TP=-1.5:LRA=11:print_format=json"
        self.assertIn(chain, run.call_args.args[0])

    def test_summary_of_ebur128_names_silence_in_three_ways(self) -> None:
        self.assertEqual(parse_ebur128_summary(EBUR128_SUMMARY), -10.3)
        for silence in ("-70.0", "-inf", "nan"):
            with self.subTest(silence=silence):
                self.assertEqual(parse_ebur128_summary(EBUR128_SUMMARY.replace("-10.3", silence)), -math.inf)
        with self.assertRaises(ValueError):
            parse_ebur128_summary("no data")

    def test_tolerance(self) -> None:
        self.assertTrue(within_target(-14.5))
        self.assertFalse(within_target(-17.0))

    def test_a_missing_file_is_named_before_ffmpeg_runs(self) -> None:
        with (
            mock.patch("reelskit.sound.loudness.subprocess.run") as run,
            self.assertRaises(FileNotFoundError) as caught,
        ):
            analyse(Path("missing.mp4"))
        self.assertIn("the file does not exist", str(caught.exception))
        run.assert_not_called()

    def test_a_video_without_sound_is_named_instead_of_the_ffmpeg_text(self) -> None:
        video = Path(self.enterContext(tempfile.TemporaryDirectory())) / "clip.mp4"
        video.write_bytes(b"x")
        stderr = (
            "Input #0, mov,mp4,m4a,3gp,3g2,mj2, from 'clip.mp4':\n"
            "  Stream #0:0[0x1](und): Video: h264 (High), yuv420p, 1080x1920, 30 fps\n"
            "Output #0, null, to 'pipe:':\n"
            "[out#0/null @ 0x1] Output file does not contain any stream\n"
            "Error opening output file -.\n"
        )
        failed = subprocess.CompletedProcess([], 1, "", stderr)
        self.enterContext(mock.patch("reelskit.sound.loudness.shutil.which", return_value="ffmpeg"))
        self.enterContext(mock.patch("reelskit.sound.loudness.subprocess.run", return_value=failed))
        with self.assertRaises(NoSoundTrackError) as caught:
            analyse(video)
        self.assertEqual(str(caught.exception), "the file has no sound track: clip.mp4")

    def test_a_damaged_file_keeps_the_reason_from_ffmpeg(self) -> None:
        video = Path(self.enterContext(tempfile.TemporaryDirectory())) / "clip.mp4"
        video.write_bytes(b"x")
        stderr = "[in#0 @ 0x1] Error opening input: Invalid data found when processing input\n"
        failed = subprocess.CompletedProcess([], 1, "", stderr)
        self.enterContext(mock.patch("reelskit.sound.loudness.shutil.which", return_value="ffmpeg"))
        self.enterContext(mock.patch("reelskit.sound.loudness.subprocess.run", return_value=failed))
        with self.assertRaisesRegex(RuntimeError, "Invalid data found"):
            analyse(video)

    def test_other_ffmpeg_errors_keep_their_text(self) -> None:
        video = Path(self.enterContext(tempfile.TemporaryDirectory())) / "clip.mp4"
        video.write_bytes(b"x")
        stderr = "  Stream #0:1[0x2](und): Audio: aac (LC), 48000 Hz, stereo\nInvalid data found\n"
        failed = subprocess.CompletedProcess([], 1, "", stderr)
        self.enterContext(mock.patch("reelskit.sound.loudness.shutil.which", return_value="ffmpeg"))
        self.enterContext(mock.patch("reelskit.sound.loudness.subprocess.run", return_value=failed))
        with self.assertRaisesRegex(RuntimeError, "Invalid data found"):
            analyse(video)


if __name__ == "__main__":
    unittest.main()
