import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from reelskit.cli.app import main
from reelskit.sound.meter import Moment, NoLoudnessError, SoundLevels
from support import scene, touch

MOMENTS = (Moment(0, -20), Moment(1, -18), Moment(3, -13.3), Moment(6, -15.5), Moment(9, -14.1), Moment(12, -70))
MOTION = {"page": "a.html", "duration": 3}
FILM = {"duration_s": 3, "size": [1080, 1920], "background": "#000000", "font": "a.ttf", "scenes": [scene()]}
AVERAGE = "the average of the whole file, also called integrated loudness"
RANGE_HINT = "between the quiet and the loud parts, only a hint in a film under 2 minutes"


class LoudnessReportTests(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(contextlib.chdir(self.enterContext(tempfile.TemporaryDirectory())))

    def report(
        self, sound: SoundLevels | Exception, *options: str, file: Path = Path("film.mp4")
    ) -> tuple[int, list[str], str]:
        """Return the exit code, the printed lines and the warnings."""
        measured = {"side_effect": [sound]} if isinstance(sound, Exception) else {"return_value": sound}
        with (
            mock.patch("reelskit.cli.loudness.measure", **measured),
            contextlib.redirect_stdout(io.StringIO()) as output,
            contextlib.redirect_stderr(io.StringIO()) as errors,
        ):
            code = main(["loudness", str(file), *options])
        return code, output.getvalue().splitlines(), errors.getvalue()

    def test_every_value_has_its_own_line_with_an_explanation(self) -> None:
        sound = mock.patch(
            "reelskit.cli.loudness.loudest_and_quietest", return_value=([MOMENTS[2], MOMENTS[4]], [MOMENTS[5]])
        )
        with sound:
            code, lines, warnings = self.report(SoundLevels(-14.052, -3.4, 1.31, MOMENTS))
        self.assertEqual((code, warnings), (0, ""))
        self.assertEqual(
            lines,
            [
                f"[OK] loudness -14.1 LUFS, target -14 LUFS (default): {AVERAGE}",
                "[OK] true peak -3.4 dB (limit -1.5): the highest point of the sound wave, also between two samples",
                f"Loudness range: 1.3 LU {RANGE_HINT}",
                "Highest short-term loudness: -13.3 LUFS in the loudest 3 seconds",
                "Loudest moments: 3.0 to 6.0 s (-13.3 LUFS), 9.0 to 12.0 s (-14.1 LUFS)",
                "Quietest moment: 12.0 to 15.0 s (silence)",
            ],
        )

    def test_only_a_peak_above_the_limit_is_a_warning(self) -> None:
        for peak, too_high in ((-1.5, ""), (-1.4, "0.1 dB quieter"), (0.4, "1.9 dB quieter")):
            with self.subTest(peak=peak):
                code, lines, warnings = self.report(SoundLevels(-13, peak, 3, MOMENTS))
                self.assertEqual(code, 0)
                self.assertEqual("[OK] true peak" in "\n".join(lines), not too_high)
                self.assertIn(too_high, warnings)
                self.assertEqual(
                    warnings.count(f"[WARN] true peak {peak} dB is above the limit of -1.5 dB"), bool(too_high)
                )

    def test_advice_about_the_peak_never_misses_the_target(self) -> None:
        missed = "lower its loudest moments. A quieter whole sound would miss the target of -14 LUFS"
        for integrated, advice in (
            (-14.2, missed),
            (-13.7, "loudest moments, or make the whole sound at least 1.2 dB quieter"),
            (-9, "loudest moments, or make the whole sound at least 1.2 dB quieter"),
            (-17, missed),
        ):
            with self.subTest(integrated=integrated):
                self.assertIn(advice, self.report(SoundLevels(integrated, -0.3, 3, MOMENTS))[2])

    def test_film_that_its_peaks_keep_quiet_is_explained(self) -> None:
        advice = (
            "[WARN] the peaks are already at -2.6 dB, so the film cannot be louder: add music or a voice, or, when "
            "other sounds play too, lower the volume of the sharpest ones, such as clicks\n"
        )
        for integrated, peak, explained in (
            (-19, -2.6, True),
            (-14.5, -2.6, False),
            (-19, -8, False),
            (-9, -2.6, False),
        ):
            with self.subTest(integrated=integrated, peak=peak):
                warnings = self.report(SoundLevels(integrated, peak, 3, MOMENTS))[2]
                self.assertEqual(advice in warnings, explained)

    def test_only_the_integrated_loudness_decides_about_the_exit_code(self) -> None:
        for integrated, target, code in ((-16, -14, 1), (-16, -16, 0), (-14.96, -14, 0), (-15.04, -14, 1)):
            with self.subTest(integrated=integrated, target=target):
                sound = SoundLevels(integrated, 0, 20, MOMENTS)
                self.assertEqual(self.report(sound, "--target", str(target))[0], code)

    def test_film_is_compared_with_the_target_of_its_project(self) -> None:
        film = Path("work/projects/reel/out/reel.mp4")
        settings = {"fps": "auto", "resolution": "auto", "target_lufs": -20}
        touch(film.parents[1] / "data" / "reel.json", json.dumps(settings).encode())
        sound = SoundLevels(-20.2, -6, 3, MOMENTS)
        for options, code, printed in (
            ((), 0, "[OK] loudness -20.2 LUFS, target -20 LUFS (from reel.json)"),
            (("--target", "-14"), 1, "[FAIL] loudness -20.2 LUFS, target -14 LUFS (your choice)"),
        ):
            with self.subTest(options=options):
                found, lines, _ = self.report(sound, *options, file=film)
                self.assertEqual((found, lines[0]), (code, f"{printed}: {AVERAGE}"))

    def test_mistake_in_the_project_never_stops_the_measurement(self) -> None:
        film = Path("work/projects/reel/out/reel.mp4")
        reel, invalid = {"target_lufs": -20}, "invalid JSON: Expecting value: line 1 column 1 (char 0)"
        two_names = "target_lufs and audio_lufs are two names for the same loudness, keep only target_lufs"
        for config, name, content, target, warning in (
            (reel | {"fps": 31}, "film", None, "-20 LUFS (from reel.json)", ""),
            (reel, "film", FILM | {"foo": 1}, "-20 LUFS (from reel.json)", "film.json: unknown fields: foo"),
            (reel, "motion", MOTION | {"foo": 1}, "-20 LUFS (from reel.json)", "foo"),
            ({}, "motion", MOTION | {"target_lufs": 3}, "-14 LUFS (default)", "not 3"),
            (reel, "motion", MOTION | {"target_lufs": -18, "audio_lufs": -16}, "-20 LUFS (from reel.json)", two_names),
            ("", "motion", MOTION, "-14 LUFS (default)", f"reel.json: {invalid}"),
        ):
            data = film.parents[1] / "data"
            touch(data / "reel.json", b"" if config == "" else json.dumps(config).encode())
            for file in ("film", "motion"):
                (data / f"{file}.json").unlink(missing_ok=True)
            if content is not None:
                touch(data / f"{name}.json", json.dumps(content).encode())
            with self.subTest(target=target, warning=warning):
                _, lines, errors = self.report(SoundLevels(-20, -6, 3, MOMENTS), file=film)
                self.assertIn(f"loudness -20.0 LUFS, target {target}", lines[0])
                self.assertIn(warning, errors)
                self.assertEqual(errors.count("\n"), 1 if warning else 0)

    def test_wrong_target_or_platform_of_the_project_is_an_error(self) -> None:
        film = Path("work/projects/reel/out/reel.mp4")
        for config, reason in (({"target_lufs": 3}, "must be from -70 to -5, not 3"), ({"platform": "tv"}, "'tv'")):
            touch(film.parents[1] / "data" / "reel.json", json.dumps(config | {"fps": 31}).encode())
            with self.subTest(config=config):
                code, lines, errors = self.report(SoundLevels(-14, -3, 3, MOMENTS), file=film)
                self.assertEqual((code, lines, errors.count("\n")), (2, [], 1))
                self.assertIn(reason, errors)

    def test_target_on_the_command_line_has_the_same_range(self) -> None:
        for value, reason in (("-3", "must be from -70 to -5, not -3"), ("nan", "must be a number")):
            with self.subTest(value=value):
                code, lines, errors = self.report(SoundLevels(-14, -3, 3, MOMENTS), "--target", value)
                self.assertEqual((code, lines, errors), (2, [], f"[FAIL] --target {reason}\n"))

    def test_short_sound_says_why_values_are_missing(self) -> None:
        lines = self.report(SoundLevels(-14, -3, None, ()))[1]
        self.assertEqual(len(lines), 3)
        self.assertIn("need at least 3 seconds of sound", lines[-1])
        lines = self.report(SoundLevels(-14, -3, None, (Moment(0, -14),)))[1]
        self.assertIn("Loudness range: not measured, it needs at least 3.4 seconds with sound", lines)
        self.assertEqual(lines[-1], "Loudest and quietest moments: none, they need more than 3 seconds of sound")
        lines = self.report(SoundLevels(-14, -3, None, (Moment(0, -14), Moment(0.1, -14.5))))[1]
        self.assertEqual(lines[-1], "Loudest and quietest moments: none, the loudness changes by less than 1 LU")

    def test_missing_quiet_moment_is_explained(self) -> None:
        for moments, reason in (
            ((Moment(0, -20), Moment(2.9, -14), Moment(5.8, -20)), "fewer than 3 seconds are left before and after"),
            ((Moment(0.3, -14), Moment(1, -20), Moment(3.3, -14.5)), "no other 3 seconds are clearly quieter"),
        ):
            with self.subTest(reason=reason):
                lines = self.report(SoundLevels(-14, -3, 5, moments))[1]
                self.assertIn(f"Quietest moment: none, {reason}", lines[-1])

    def test_silent_sound_is_a_failed_check(self) -> None:
        reason = "the sound track is silent: film.mp4"
        self.assertEqual(self.report(NoLoudnessError(reason)), (1, [f"[FAIL] {reason}"], ""))


if __name__ == "__main__":
    unittest.main()
