import contextlib
import io
import math
import os
import subprocess
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path
from unittest import mock

from reelskit.cli.app import main
from reelskit.delivery.preview_image import (
    FORMATS,
    HEADROOM,
    MAX_TRIES,
    STOP_AT_LIMITS,
    Recipe,
    Request,
    Result,
    Source,
    choose_part,
    find_encoder,
    plan,
    require_ending,
    save,
    search,
)
from reelskit.delivery.timing import Span
from reelskit.standards import PREVIEW_IMAGE_MB, PREVIEW_IMAGE_S
from support import touch


def recipes(
    kind: str, film: tuple[int, int] = (1080, 30), frames: int = 90, width: int | None = None, fps: str | None = None
) -> list[Recipe]:
    """Plan a part of a film with this width and frame rate, with the options of the command."""
    source = Source(Path("film.mp4"), film[0], film[0] * 16 // 9, Fraction(film[1]), Span(0, frames, film[1]), 0)
    return plan(Request(FORMATS[kind], 1, width, None if fps is None else Fraction(fps)), source)


def steps(items: list[Recipe]) -> list[tuple[float, int, str]]:
    return [(float(item.fps), item.width, item.detail.name) for item in items]


class PartTests(unittest.TestCase):
    def test_missing_moment_gives_a_part_of_the_usual_length(self) -> None:
        self.assertEqual(PREVIEW_IMAGE_S, 3)
        for start, end, seconds in ((None, None, (0, 3)), (2, None, (2, 5)), (None, 7, (4, 7)), (None, 1, (0, 1))):
            with self.subTest(start=start, end=end):
                part = choose_part(start, end, 12, 30)
                self.assertEqual((part.start, part.start + part.duration), seconds)

    def test_part_ends_with_the_film(self) -> None:
        self.assertEqual(choose_part(11, None, 12, 30).frames, range(330, 360))
        self.assertEqual(choose_part(None, None, 2, 30).frames, range(60))

    def test_moment_outside_the_film_is_refused(self) -> None:
        for start, end in ((12, None), (-1, None), (None, 13), (None, 0), (5, 4), (math.nan, None)):
            with (
                self.subTest(start=start, end=end),
                self.assertRaisesRegex(ValueError, "choose a range from 0 to 12 s"),
            ):
                choose_part(start, end, 12, 30)


class PlanTests(unittest.TestCase):
    def test_frame_rate_is_reduced_first_then_width_then_detail(self) -> None:
        rates = [(rate, 540, "256 colors") for rate in (25, 20, 12.5, 10)]
        widths = [(10, width, "256 colors") for width in (450, 360, 270)]
        self.assertEqual(steps(recipes("gif")), [*rates, *widths, (10, 270, "128 colors")])

    def test_every_step_should_give_a_smaller_file(self) -> None:
        for kind in FORMATS:
            for fps in (12, 24, 30, 60):
                weights = [item.weight for item in recipes(kind, (1080, fps))]
                with self.subTest(kind=kind, fps=fps):
                    self.assertEqual(weights, sorted(set(weights), reverse=True))

    def test_gif_waits_a_whole_number_of_hundredths(self) -> None:
        for fps in (10, 24, 25, 30, 60):
            for rate in {item.fps for item in recipes("gif", (1080, fps))}:
                with self.subTest(film=fps, rate=rate):
                    self.assertEqual((100 / rate).denominator, 1)
                    self.assertLessEqual(rate, fps)

    def test_other_formats_leave_out_frames_evenly(self) -> None:
        for fps, expected in ((60, [30, 20, 15, 12, 10]), (30, [30, 15, 10]), (25, [25, 12.5]), (8, [8])):
            for kind in ("webp", "apng"):
                with self.subTest(film=fps, kind=kind):
                    rates = dict.fromkeys(float(item.fps) for item in recipes(kind, (1080, fps)))
                    self.assertEqual(list(rates), expected)

    def test_wanted_width_and_frame_rate_are_kept(self) -> None:
        kept = steps(recipes("apng", width=700, fps="12.5"))
        self.assertEqual(kept, [(12.5, 700, name) for name in ("full color", "256 colors", "128 colors")])

    def test_picture_is_never_wider_than_the_film(self) -> None:
        self.assertEqual({item.width for item in recipes("webp", (480, 30))}, {450, 360, 270})
        self.assertEqual({item.width for item in recipes("webp", (200, 30))}, {200})
        with self.assertRaisesRegex(ValueError, "--width 1081 is too large: choose 1080 or less"):
            recipes("webp", width=1081)

    def test_impossible_frame_rate_is_explained(self) -> None:
        with self.assertRaisesRegex(ValueError, "hundredths of a second: choose --fps 25, 20, 12.5, 10"):
            recipes("gif", fps="30")
        with self.assertRaisesRegex(ValueError, "--fps 50 is too high: choose 30 or less"):
            recipes("webp", fps="50")

    def test_part_with_one_picture_is_refused(self) -> None:
        self.assertEqual(len(recipes("gif", frames=6)), 8)
        with self.assertRaisesRegex(ValueError, "fewer than two pictures at 10 fps, choose 0.2 s or more"):
            recipes("gif", frames=5)


class SearchTests(unittest.TestCase):
    """The size of a file follows its weight, but on some films it falls faster or slower than on others."""

    def setUp(self) -> None:
        self.plan = recipes("gif", (1080, 60))
        self.tries: list[Recipe] = []

    def size(self, recipe: Recipe, power: float) -> int:
        return round(10_000_000 * math.pow(recipe.weight / self.plan[0].weight, power))

    def search(self, limit: int, power: float = 1, stop: int = 10**18) -> Result:
        self.tries.clear()

        def weigh(recipe: Recipe) -> int:
            self.tries.append(recipe)
            return min(self.size(recipe, power), stop)

        result = search(self.plan, weigh, limit)
        self.assertLessEqual(len(self.tries), MAX_TRIES)
        self.assertEqual(len(set(self.tries)), len(self.tries))
        return result

    def test_best_settings_are_kept_when_the_first_file_is_small_enough(self) -> None:
        self.assertEqual(self.search(10_000_000).recipe, self.plan[0])
        self.assertEqual(len(self.tries), 1)

    def test_result_fits_whenever_the_smallest_file_does(self) -> None:
        for power in (0.4, 0.7, 1, 1.5, 3):
            for limit in range(self.size(self.plan[-1], power), 11_000_000, 50_000):
                with self.subTest(power=power, limit=limit):
                    self.assertLessEqual(self.search(limit, power).size, limit)

    def test_usual_film_gets_the_best_settings_below_the_limit(self) -> None:
        for recipe in self.plan:
            with self.subTest(recipe=recipe):
                self.assertEqual(self.search(round(self.size(recipe, 1) / 0.94)).recipe, recipe)

    def test_impossible_limit_is_proved_with_the_smallest_file(self) -> None:
        for power in (0.1, 1, 3):
            with self.subTest(power=power):
                self.assertEqual(self.search(1000, power).recipe, self.plan[-1])

    def test_smallest_try_is_named_when_fewer_colors_give_a_larger_file(self) -> None:
        sizes = dict.fromkeys(self.plan, 9000) | {self.plan[-1]: 10_000}
        self.assertEqual(search(self.plan, sizes.__getitem__, 8000).size, 9000)

    def test_try_that_ends_early_leads_to_the_same_result(self) -> None:
        for kind in FORMATS:
            for fps in (8, 24, 30, 60):
                plan = recipes(kind, (2160, fps))
                self.assertGreater(STOP_AT_LIMITS, plan[0].weight / plan[-1].weight / HEADROOM)
        for power in (0.4, 1, 3):
            for limit in range(self.size(self.plan[-1], power), 500_000, 2_000):
                whole, tries = self.search(limit, power), list(self.tries)
                with self.subTest(power=power, limit=limit):
                    self.assertEqual(self.search(limit, power, STOP_AT_LIMITS * limit), whole)
                    self.assertEqual(self.tries, tries)

    def test_smallest_settings_are_named_when_every_try_ends_early(self) -> None:
        self.assertEqual(search(self.plan, lambda _: 20_000, 1000).recipe, self.plan[-1])

    def test_reductions_are_named(self) -> None:
        self.assertEqual(self.plan[0].reductions(self.plan[0]), [])
        self.assertEqual(self.plan[2].reductions(self.plan[0]), ["frame rate from 25 to 12.5 fps"])
        self.assertEqual(
            self.plan[-1].reductions(self.plan[0]),
            ["frame rate from 25 to 10 fps", "width from 540 to 270 px", "detail from 256 colors to 128 colors"],
        )


class SaveTests(unittest.TestCase):
    def test_refusal_does_not_need_the_whole_file(self) -> None:
        source = Source(Path("film.mp4"), 1080, 1920, Fraction(30), Span(0, 5400, 30), 0)
        for limit, size in ((5e6, "100"), (1000, "100"), (50e6, "1000")):
            request = Request(FORMATS["apng"], limit)
            with (
                self.subTest(limit=limit),
                mock.patch("reelskit.delivery.preview_image.encode", side_effect=lambda *arguments: arguments[-1]),
                self.assertRaisesRegex(ValueError, f"the smallest try has more than {size} MB at 270 px, 10 fps"),
            ):
                save(request, source, plan(request, source), "apng", Path("preview.png"))

    def test_endless_limit_gives_a_size_that_ffmpeg_accepts(self) -> None:
        self.assertEqual(Request(FORMATS["gif"], math.inf).stop, 10**18)


class EncoderTests(unittest.TestCase):
    def test_missing_library_is_explained(self) -> None:
        unknown = subprocess.CompletedProcess([], 0, b"Codec 'libwebp' is not recognized by FFmpeg.\n", b"")
        found = mock.patch("shutil.which", return_value="ffmpeg")
        with found, mock.patch("subprocess.run", return_value=unknown), self.assertRaises(RuntimeError) as caught:
            find_encoder(FORMATS["webp"])
        self.assertIn(
            "no libwebp encoder, so it cannot save webp: use --format gif or --format apng", str(caught.exception)
        )

    def test_missing_ffmpeg_is_explained(self) -> None:
        with mock.patch.dict(os.environ, PATH=""), self.assertRaisesRegex(RuntimeError, "ffmpeg.* not found in PATH"):
            find_encoder(FORMATS["gif"])


class CommandTests(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(contextlib.chdir(self.enterContext(tempfile.TemporaryDirectory())))
        self.output = self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.errors = self.enterContext(contextlib.redirect_stderr(io.StringIO()))

    def test_name_of_the_file_must_match_the_format(self) -> None:
        for kind, name in (("gif", "a.GIF"), ("webp", "a.webp"), ("apng", "a.png"), ("apng", "b/a.apng")):
            require_ending(FORMATS[kind], Path(name))
        for kind, name in (("gif", "a.webp"), ("webp", "a"), ("apng", "a.gif")):
            with self.subTest(kind=kind, name=name), self.assertRaisesRegex(ValueError, "--out must end with"):
                require_ending(FORMATS[kind], Path(name))

    def test_wrong_file_name_stops_the_command_before_any_work(self) -> None:
        touch(Path("reel/data/film.json"), b"{}")
        self.assertEqual(main(["preview-image", "reel", "--format", "apng", "--out", "reel.gif"]), 2)
        self.assertIn("--out must end with .png or .apng for apng, not 'reel.gif'", self.errors.getvalue())
        self.assertEqual([path.name for path in Path().iterdir()], ["reel"])

    def test_missing_project_is_explained(self) -> None:
        self.assertEqual(main(["preview-image", "missing"]), 2)
        self.assertIn("missing", self.errors.getvalue())

    def test_wrong_numbers_are_refused(self) -> None:
        for option in ("--max-mb", "--fps", "--width"):
            for value in ("0", "-1", "nan", "inf", "much"):
                with self.subTest(option=option, value=value), self.assertRaises(SystemExit) as caught:
                    main(["preview-image", "reel", option, value])
                self.assertEqual(caught.exception.code, 2)

    def test_huge_limit_is_accepted(self) -> None:
        touch(Path("reel/data/film.json"), b"{}")
        with mock.patch("reelskit.cli.preview_image.find_encoder", return_value="gif"):
            self.assertEqual(main(["preview-image", "reel", "--max-mb", "1e305"]), 2)
        self.assertIn("film.json", self.errors.getvalue())

    def test_usual_limit_is_five_megabytes(self) -> None:
        self.assertEqual(PREVIEW_IMAGE_MB, 5)
        with self.assertRaises(SystemExit):
            main(["preview-image", "--help"])
        self.assertIn("size limit (default: 5)", self.output.getvalue())


if __name__ == "__main__":
    unittest.main()
