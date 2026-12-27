import math
import os
import tempfile
import unittest
from collections.abc import Sequence
from pathlib import Path
from random import Random

from reelskit.film import stabilize
from reelskit.film.stabilize import CACHE, EDGE_PX, Move, Plan, Shot, plan, steady, strength, transform
from reelskit.standards import DEFAULT_STABILIZE, MAX_STABILIZE_ZOOM, STABILIZE_SMOOTHING_S
from support import movements, touch

SIZE = (1080, 1920)
FOUND = "#      accuracy = 15\n0 0 0 0 0 1\n1 2 -3 0.01 0 0\n2 0 0 0 0 1\n3 1 0 0 0 0\n"


def shaky_path(count: int, shake: float = 12, pan: float = 0, seed: int = 1) -> list[Move]:
    """Return where a hand holds the camera in every picture."""
    random = Random(seed)
    return [
        (pan * n + random.uniform(-shake, shake), random.uniform(-shake, shake), random.uniform(-shake, shake) / 1500)
        for n in range(count)
    ]


def roughness(values: Sequence[float]) -> float:
    """Return how much the speed changes from picture to picture."""
    changes = [after - 2 * now + before for before, now, after in zip(values, values[1:], values[2:], strict=False)]
    return math.sqrt(sum(change**2 for change in changes) / len(changes))


def corners(move: Move, visible: float, size: tuple[int, int]) -> list[tuple[float, float]]:
    """Return the places in the recording that are shown in the corners, like the formula of ``vidstabtransform``."""
    x, y, angle = move
    cosine, sine = math.cos(angle) * visible, math.sin(angle) * visible
    places = [(right * size[0] / 2, low * size[1] / 2) for right in (-1, 1) for low in (-1, 1)]
    return [(cosine * across + sine * down - x, -sine * across + cosine * down - y) for across, down in places]


class StrengthTests(unittest.TestCase):
    def test_switch_and_number_give_a_strength(self) -> None:
        for value, expected in ((True, DEFAULT_STABILIZE), (False, 0), (0, 0), (1, 1), (0.3, 0.3)):
            with self.subTest(value=value):
                self.assertEqual(strength(value), expected)

    def test_other_values_are_refused(self) -> None:
        wrong: tuple[object, ...] = (1.01, -0.1, "true", None, [], math.nan)
        for value in wrong:
            with (
                self.subTest(value=value),
                self.assertRaisesRegex(ValueError, "stabilize must be true, false or a number from 0 to 1"),
            ):
                strength(value)


class PlanTests(unittest.TestCase):
    def test_calm_path_has_a_fraction_of_the_shake(self) -> None:
        path = shaky_path(90, pan=4)
        planned = plan(movements(path), SIZE, 30, 0.5)
        for axis in range(3):
            calm = [place[axis] - move[axis] for place, move in zip(path, planned.moves, strict=True)]
            self.assertLess(roughness(calm), roughness([place[axis] for place in path]) / 10)

    def test_higher_strength_is_calmer(self) -> None:
        path = shaky_path(90)
        rest = []
        for asked in (0.1, 0.5, 1):
            moves = plan(movements(path), SIZE, 30, asked).moves
            rest.append(roughness([place[0] - move[0] for place, move in zip(path, moves, strict=True)]))
        self.assertEqual(rest, sorted(rest, reverse=True))

    def test_even_pan_stays_and_needs_no_zoom(self) -> None:
        planned = plan([None, *[(6.0, -2.0, 0.0)] * 59], SIZE, 30, 1)
        self.assertLess(max(abs(value) for move in planned.moves for value in move), 1e-9)
        self.assertLess(planned.zoom, 0.01)

    def test_first_and_last_picture_and_both_sides_of_a_cut_stay_in_place(self) -> None:
        shots = [movements(shaky_path(40, seed=seed)) for seed in (1, 2)]
        moves = plan([*shots[0], *shots[1]], SIZE, 30, 0.5).moves
        self.assertEqual(len(moves), 80)
        for picture in (0, 39, 40, 79):
            for value in moves[picture]:
                self.assertAlmostEqual(value, 0)
        self.assertEqual(moves[:40], plan(shots[0], SIZE, 30, 0.5).moves)

    def test_zoom_covers_every_corner_of_every_picture(self) -> None:
        for size in (SIZE, SIZE[::-1]):
            for asked in (0.2, 1):
                with self.subTest(size=size, asked=asked):
                    planned = plan(movements(shaky_path(120, shake=25)), size, 30, asked)
                    shown = [corner for move in planned.moves for corner in corners(move, planned.visible, size)]
                    room = min(min(size[0] / 2 - abs(x), size[1] / 2 - abs(y)) for x, y in shown)
                    self.assertAlmostEqual(room, EDGE_PX, places=6)

    def test_strong_shake_lowers_the_strength_and_not_the_limit_of_the_zoom(self) -> None:
        planned = plan(movements(shaky_path(90, shake=140)), SIZE, 30, 1)
        self.assertLessEqual(planned.zoom, MAX_STABILIZE_ZOOM)
        self.assertGreater(planned.zoom, MAX_STABILIZE_ZOOM / 2)
        self.assertLess(planned.used, planned.asked)
        self.assertEqual(plan(movements(shaky_path(90)), SIZE, 30, 1).used, 1)

    def test_time_and_not_the_number_of_pictures_decides_how_calm_the_path_is(self) -> None:
        for fps in (24, 60):
            slow_sway = [(20 * math.sin(2 * math.pi * n / fps), 0.0, 0.0) for n in range(6 * fps)]
            moves = plan(movements(slow_sway), SIZE, fps, 0.5).moves
            kept = max(abs(slow_sway[n][0] - moves[n][0]) for n in range(2 * fps, 4 * fps)) / 20
            with self.subTest(fps=fps):
                self.assertAlmostEqual(kept, math.exp(-((math.pi * STABILIZE_SMOOTHING_S) ** 2) / 2), delta=0.02)

    def test_clip_of_no_or_one_picture_needs_nothing(self) -> None:
        self.assertEqual(plan([], SIZE, 30, 0.5).moves, ())
        planned = plan([None], SIZE, 30, 0.5)
        self.assertEqual((planned.moves, planned.zoom), (((0.0, 0.0, 0.0),), 0))


class MovesFileTests(unittest.TestCase):
    def test_file_begins_at_the_first_picture_of_the_run(self) -> None:
        file = Path(self.enterContext(tempfile.TemporaryDirectory())) / "moves.trf"
        planned = Plan(((0.0, 0.0, 0.0), (1.5, -2.0, 0.01), (3.0, 0.0, 0.0)), 0.9, 0.5, 0.5)
        planned.save(file)
        self.assertEqual(file.read_text(encoding="ascii").count("\n"), 3)
        planned.save(file, 1)
        zoom = f"{100 * (1 - 0.9):.5f}"
        self.assertEqual(
            file.read_text(encoding="ascii"),
            f"0 1.5000 -2.0000 0.0100000 {zoom} 0\n1 3.0000 0.0000 0.0000000 {zoom} 0\n",
        )
        self.assertAlmostEqual(planned.zoom, 0.1111, places=4)

    def test_filter_applies_the_moves_as_they_are(self) -> None:
        *_, applied = transform("moves.trf")
        for option in ("input=moves.trf", "relative=0", "smoothing=0", "optzoom=0"):
            self.assertIn(option, applied.partition("=")[2].split(":"))


class MeasureTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.file = touch(self.root / "clip.mp4")
        self.commands: list[list[str]] = []
        self.folders: list[Path] = []

    def run_ffmpeg(self, arguments: list[str], folder: Path) -> None:
        self.commands.append(arguments)
        self.folders.append(folder)
        name = "found.trf" if len(self.commands) % 2 else "global_motions.trf"
        (folder / name).write_text(FOUND, encoding="ascii")

    def steady(self, asked: float = 0.5, start: str = "1", size: tuple[int, int] = SIZE) -> Plan:
        shot = Shot(self.file, ["-ss", start, "-i", str(self.file)], ["fps=30"], size, 4, 30)
        return steady(shot, asked, self.root, self.run_ffmpeg)

    def test_movement_is_measured_in_small_pictures_and_planned_in_full_size(self) -> None:
        with_scale = stabilize._movements(FOUND, (2, 2))
        self.assertEqual(with_scale, [None, (4, -6, 0.01), None, (2, 0, 0)])
        self.assertEqual(self.steady(), plan(with_scale, SIZE, 30, 0.5))
        find, write = self.commands
        self.assertEqual(find[:4], ["-ss", "1", "-i", str(self.file)])
        filters = find[find.index("-vf") + 1]
        self.assertTrue(filters.startswith("fps=30,scale=540:960:"), filters)
        self.assertEqual(find[find.index("-frames:v") + 1], "4")
        self.assertNotIn(str(self.file), write)

    def test_small_clip_is_not_enlarged_for_the_measurement(self) -> None:
        self.steady(size=(360, 640))
        self.assertIn("scale=360:640:", self.commands[0][self.commands[0].index("-vf") + 1])

    def test_second_use_of_the_same_pictures_reads_the_cache_with_any_strength(self) -> None:
        first = self.steady()
        self.assertEqual(self.steady(), first)
        self.steady(asked=1)
        self.assertEqual(len(self.commands), 2)
        self.assertEqual(len(list((self.root / CACHE).iterdir())), 1)
        self.assertFalse(any(folder.exists() for folder in self.folders))

    def test_another_part_or_a_changed_video_is_measured_again(self) -> None:
        self.steady()
        self.steady(start="2")
        self.assertEqual(len(self.commands), 4)
        state = self.file.stat()
        os.utime(self.file, ns=(state.st_atime_ns, state.st_mtime_ns + 2_000_000_000))
        self.steady()
        self.assertEqual(len(self.commands), 6)

    def test_empty_result_in_the_cache_is_measured_again(self) -> None:
        planned = self.steady()
        (saved,) = (self.root / CACHE).iterdir()
        saved.write_text("", encoding="ascii")
        self.assertEqual(self.steady(), planned)
        self.assertEqual(len(self.commands), 4)

    def test_failed_measurement_leaves_nothing_in_the_cache(self) -> None:
        for problem in (RuntimeError, KeyboardInterrupt):

            def stop(arguments: list[str], folder: Path, problem: type[BaseException] = problem) -> None:
                self.run_ffmpeg(arguments, folder)
                raise problem

            shot = Shot(self.file, [], ["fps=30"], SIZE, 4, 30)
            with self.subTest(problem=problem):
                self.assertRaises(problem, steady, shot, 0.5, self.root, stop)
                self.assertEqual(list((self.root / CACHE).iterdir()), [])


if __name__ == "__main__":
    unittest.main()
