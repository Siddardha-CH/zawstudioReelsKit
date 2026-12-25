import subprocess
import tempfile
import unittest
from collections.abc import Sequence
from pathlib import Path
from unittest import mock

from reelskit.sound.loudness import SILENCE_LUFS, NoSoundTrackError
from reelskit.sound.meter import (
    Moment,
    NoLoudnessError,
    SoundLevels,
    loudest_and_quietest,
    measure,
    parse_meter_output,
)

SUMMARY = """
[Parsed_ebur128_0 @ 0x1] Summary:

  Integrated loudness:
    I:         -14.1 LUFS
    Threshold: -24.4 LUFS

  Loudness range:
    LRA:         1.3 LU
    Threshold: -34.3 LUFS
    LRA low:   -15.3 LUFS
    LRA high:  -14.0 LUFS

  True peak:
    Peak:       -3.4 dBFS
"""
BEFORE_THE_FIRST_WINDOW = ["-120.691"] * 29


def printed(short_term: Sequence[str], integrated: str = "-14.052", spread: str = "1.310", first: float = 0) -> str:
    """Return what ffmpeg prints for every 0.1 s of a sound."""
    return "\n".join(
        f"frame:{index:<4} pts:{index * 4800:<7} pts_time:{first + index / 10:g}\nlavfi.r128.M=-15.004\n"
        f"lavfi.r128.S={level}\nlavfi.r128.I={integrated}\nlavfi.r128.LRA={spread}\nlavfi.r128.LRA.low=-15.310\n"
        "lavfi.r128.LRA.high=-14.000\nlavfi.r128.true_peaks_ch0=0.676\nlavfi.r128.true_peak=0.676"
        for index, level in enumerate(short_term)
    )


def moments(*parts: tuple[float, float]) -> list[Moment]:
    """Return a moment every 0.1 s from parts with a loudness and a length in seconds."""
    levels = [lufs for lufs, seconds in parts for _ in range(round(seconds * 10))]
    return [Moment(index / 10, lufs) for index, lufs in enumerate(levels)]


def places(found: Sequence[Moment]) -> list[tuple[float, float]]:
    return [(moment.start, moment.lufs) for moment in found]


class MeterOutputTests(unittest.TestCase):
    def test_values_come_from_the_last_step_and_the_summary(self) -> None:
        values = printed([*BEFORE_THE_FIRST_WINDOW, "-14.110", "-13.300", "-13.400", "-13.500", "-13.600"])
        sound = parse_meter_output(values, SUMMARY, "film.mp4")
        self.assertEqual((sound.integrated, sound.peak, sound.spread), (-14.052, -3.4, 1.31))
        self.assertEqual(places(sound.moments), [(0, -14.11), (0.1, -13.3), (0.2, -13.4), (0.3, -13.5), (0.4, -13.6)])
        self.assertEqual(sound.moments[0].end, 3)

    def test_silence_is_the_same_in_ffmpeg_7_and_8(self) -> None:
        for silence in ("nan", "-156.700", "-inf"):
            with self.subTest(silence=silence):
                sound = parse_meter_output(printed([*BEFORE_THE_FIRST_WINDOW, "-20.000", silence]), SUMMARY, "a.wav")
                self.assertEqual([moment.lufs for moment in sound.moments], [-20, SILENCE_LUFS])
                self.assertEqual([moment.silent for moment in sound.moments], [False, True])

    def test_sound_that_starts_later_in_a_film_has_its_real_times(self) -> None:
        values = printed([*BEFORE_THE_FIRST_WINDOW, "-20.000"], first=4.021)
        self.assertEqual(places(parse_meter_output(values, SUMMARY, "a.mp4").moments), [(4, -20)])

    def test_first_moment_never_starts_before_the_file(self) -> None:
        values = printed([*BEFORE_THE_FIRST_WINDOW, "-20.000"], first=-0.021)
        self.assertEqual(str(parse_meter_output(values, SUMMARY, "a.mp4").moments[0].start), "0.0")

    def test_sound_shorter_than_three_seconds_has_no_range_and_no_moments(self) -> None:
        sound = parse_meter_output(printed(BEFORE_THE_FIRST_WINDOW, "-20.000", "0.000"), SUMMARY, "a.wav")
        self.assertEqual(sound, SoundLevels(-20, -3.4, None, ()))

    def test_range_needs_five_moments_with_sound(self) -> None:
        for levels, spread in ((["-20"] * 4, None), (["-20"] * 4 + ["nan"] * 9, None), (["-20"] * 5, 1.31)):
            with self.subTest(levels=levels):
                sound = parse_meter_output(printed([*BEFORE_THE_FIRST_WINDOW, *levels]), SUMMARY, "a.wav")
                self.assertEqual(sound.spread, spread)

    def test_silent_and_too_short_sound_is_named(self) -> None:
        for steps, integrated, reason in (
            (0, "-70.000", "the sound track is shorter than 0.4 seconds, too short to measure: quiet.mp4"),
            (3, "-70.000", "the sound track is shorter than 0.4 seconds, too short to measure: quiet.mp4"),
            (4, "-70.000", "the sound track is silent: quiet.mp4"),
            (50, "-70.000", "the sound track is silent: quiet.mp4"),
        ):
            with self.subTest(steps=steps), self.assertRaises(NoLoudnessError) as caught:
                parse_meter_output(printed(["nan"] * steps, integrated), SUMMARY, "quiet.mp4")
            self.assertEqual(str(caught.exception), reason)

    def test_output_without_a_result_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "no ebur128 result"):
            parse_meter_output("", "no data", "film.mp4")


class MeasureTests(unittest.TestCase):
    def setUp(self) -> None:
        self.film = Path(self.enterContext(tempfile.TemporaryDirectory())) / "clip.mp4"
        self.film.write_bytes(b"x")
        self.enterContext(mock.patch("reelskit.sound.loudness.shutil.which", return_value="ffmpeg"))
        self.ffmpeg = self.enterContext(mock.patch("reelskit.sound.loudness.subprocess.run"))

    def test_one_pass_gives_every_value(self) -> None:
        values = printed([*BEFORE_THE_FIRST_WINDOW, "-14.110"])
        self.ffmpeg.return_value = subprocess.CompletedProcess([], 0, values, SUMMARY)
        self.assertEqual(measure(self.film), SoundLevels(-14.052, -3.4, None, (Moment(0, -14.11),)))
        self.ffmpeg.assert_called_once()
        self.assertIn("ebur128=peak=true:metadata=1,ametadata=mode=print:file=-", self.ffmpeg.call_args.args[0])

    def test_film_without_sound_is_named(self) -> None:
        stderr = "Input #0, mov, from 'clip.mp4':\n  Stream #0:0: Video: h264, 30 fps\nError opening output file -.\n"
        self.ffmpeg.return_value = subprocess.CompletedProcess([], 1, "", stderr)
        with self.assertRaisesRegex(NoSoundTrackError, "the file has no sound track: clip.mp4"):
            measure(self.film)


class MomentTests(unittest.TestCase):
    def test_neighbours_that_only_touch_do_not_overlap(self) -> None:
        for start, overlaps in ((0.3, True), (3.2, True), (3.3, False), (6, False)):
            with self.subTest(start=start):
                self.assertEqual(Moment(start, -14).overlaps(Moment(0.3, -20)), overlaps)
                self.assertEqual(Moment(0.3, -20).overlaps(Moment(start, -14)), overlaps)

    def test_two_moments_of_each_kind_are_found(self) -> None:
        sound = moments((-20, 4), (-12, 1), (-20, 4), (-30, 1), (-20, 4), (-14, 1), (-20, 4), (-26, 1), (-20, 4))
        loudest, quietest = loudest_and_quietest(sound)
        self.assertEqual(places(loudest), [(4, -12), (14, -14)])
        self.assertEqual(places(quietest), [(9, -30), (19, -26)])

    def test_one_long_loud_part_is_listed_once(self) -> None:
        loudest, quietest = loudest_and_quietest(moments((-30, 5), (-14, 3), (-14.5, 3), (-14.2, 9)))
        self.assertEqual(places(loudest), [(5, -14)])
        self.assertEqual(places(quietest), [(0, -30)])

    def test_moments_never_overlap(self) -> None:
        loudest, quietest = loudest_and_quietest(moments((-10, 0.1), (-20, 2.8), (-11, 0.1), (-19, 0.1), (-12, 0.1)))
        self.assertEqual(places(loudest), [(0, -10)])
        self.assertEqual(places(quietest), [(3, -19)])

    def test_two_equally_loud_moments_leave_no_quietest_one(self) -> None:
        loudest, quietest = loudest_and_quietest(moments((-10, 0.1), (-20, 2.9), (-10.5, 0.2)))
        self.assertEqual(places(loudest), [(0, -10), (3, -10.5)])
        self.assertEqual(quietest, [])

    def test_second_loudest_is_never_below_the_second_quietest(self) -> None:
        loudest, quietest = loudest_and_quietest(moments((-30, 3), (-50, 3), (-10, 3), (-15, 3), (-20, 3)))
        self.assertEqual(places(loudest), [(6, -10), (0, -30)])
        self.assertEqual(places(quietest), [(3, -50)])

    def test_silence_between_two_loud_parts_is_the_quietest(self) -> None:
        loudest, quietest = loudest_and_quietest(moments((-14, 4), (SILENCE_LUFS, 4), (-15, 4)))
        self.assertEqual(places(loudest), [(0, -14), (8, -15)])
        self.assertEqual([moment.silent for moment in quietest], [True])

    def test_even_or_missing_sound_has_no_moments(self) -> None:
        for sound in ([], moments((-14, 5)), moments((-14, 5), (-14.9, 5))):
            with self.subTest(moments=len(sound)):
                self.assertEqual(loudest_and_quietest(sound), ([], []))


if __name__ == "__main__":
    unittest.main()
