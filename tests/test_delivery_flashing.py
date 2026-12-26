from __future__ import annotations

import importlib.util
import tempfile
import unittest
import weakref
from collections.abc import Iterable, Iterator
from itertools import pairwise
from pathlib import Path
from subprocess import CompletedProcess
from typing import TYPE_CHECKING
from unittest import mock

from reelskit import standards
from reelskit.delivery.footage import Clip

HAS_NUMPY = importlib.util.find_spec("numpy") is not None

if TYPE_CHECKING or HAS_NUMPY:
    import numpy as np

    from reelskit.delivery import flashing
    from reelskit.delivery.flashing import COLUMNS, LINEAR, ROWS, Flashing, Frame, find

type Color = tuple[int, int, int]

RATE = 30
BLACK, WHITE, RED = (0, 0, 0), (255, 255, 255), (230, 0, 0)


def gray(luminance: float) -> Color:
    """Return the gray that has at least this relative luminance."""
    value = int(np.searchsorted(LINEAR, luminance))
    return value, value, value


def plain(color: Color) -> Frame:
    return np.full((ROWS, COLUMNS, 3), color, np.uint8)


def patch(color: Color, *corners: tuple[int, int], size: int = 28) -> Frame:
    """Return a black picture with squares of this color. The corners are a column and a row."""
    picture = plain(BLACK)
    for column, row in corners:
        picture[row : row + size, column : column + size] = color
    return picture


def blinking(first: Frame, second: Frame, half: int, times: int) -> list[Frame]:
    """Show two pictures in turns, each of them for ``half`` frames."""
    return ([first] * half + [second] * half) * times


@unittest.skipUnless(HAS_NUMPY, "numpy is not installed")
class FlashingTests(unittest.TestCase):
    def only(self, frames: Iterable[Frame], rate: int = RATE) -> Flashing:
        parts = find(frames, rate)
        self.assertEqual(len(parts), 1, parts)
        return parts[0]

    def test_ten_flashes_in_one_second_fail(self) -> None:
        burst = blinking(plain(WHITE), plain(BLACK), 3, 10)
        still = [plain(BLACK)] * 60
        part = self.only([*still, *burst, *still, *still], 60)
        self.assertEqual((part.span.start, part.flashes, part.red, part.loops), (1, 10, False, False))
        self.assertAlmostEqual(part.span.start + part.span.duration, 2, delta=0.1)

    def test_three_flashes_in_one_second_pass_and_four_fail(self) -> None:
        self.assertEqual(standards.MAX_FLASHES_PER_S, 3)
        self.assertEqual(find(blinking(plain(WHITE), plain(BLACK), 5, 9), RATE), [])
        self.assertEqual(self.only(blinking(plain(WHITE), plain(BLACK), 3, 12), 24).flashes, 4)

    def test_flash_needs_a_tenth_of_the_brightness_and_a_dark_state(self) -> None:
        states = {
            (0.5, 0.59): False,
            (0.5, 0.61): True,
            (0.0, 0.09): False,
            (0.82, 1.0): False,
            (0.78, 1.0): True,
        }
        for (dark, light), dangerous in states.items():
            with self.subTest(dark=dark, light=light):
                frames = blinking(plain(gray(light)), plain(gray(dark)), 2, 15)
                self.assertEqual(bool(find(frames, RATE)), dangerous)

    def test_flash_that_takes_several_frames_is_counted(self) -> None:
        wave = [0.2, 0.25, 0.3, 0.35, 0.4, 0.45, 0.5, 0.45, 0.4, 0.35, 0.3, 0.25]
        part = self.only([plain(gray(value)) for value in wave] * 10, 60)
        self.assertEqual(part.flashes, 5)

    def test_slow_fades_pass(self) -> None:
        fade = [plain((value, value, value)) for value in range(0, 256, 17)]
        self.assertEqual(find([*fade, *reversed(fade)] * 4, RATE), [])

    def test_quick_cuts_between_different_pictures_pass(self) -> None:
        random = np.random.default_rng(180)
        blocks = np.ones((10, 10, 1), np.uint8)
        shots = [np.kron(random.integers(0, 256, (16, 9, 3), np.uint8), blocks) for _ in range(6)]
        self.assertEqual(find([shot for shot in shots * 3 for _ in range(5)], RATE), [])

    def test_area_counts_within_one_field_of_view(self) -> None:
        self.assertAlmostEqual(flashing.MAX_AREA / (COLUMNS * ROWS), 0.066, delta=0.001)
        areas = {
            "small": (patch(WHITE, (30, 60)), False),
            "two neighbours": (patch(WHITE, (10, 60), (40, 60)), True),
            "far apart": (patch(WHITE, (30, 0), (30, 130)), False),
        }
        for name, (picture, dangerous) in areas.items():
            with self.subTest(area=name):
                self.assertEqual(bool(find(blinking(picture, plain(BLACK), 2, 15), RATE)), dangerous)

    def test_red_flash_fails_at_equal_brightness(self) -> None:
        luminance = float(LINEAR[RED[0]]) * 0.2126
        part = self.only(blinking(plain(RED), plain(gray(luminance)), 3, 10))
        self.assertEqual((part.flashes, part.red), (5, True))

    def test_red_flash_needs_a_saturated_red_and_a_clear_change_of_color(self) -> None:
        green = (0, 130, 0)
        states: dict[str, tuple[Color, Color, bool]] = {
            "76% red": ((190, 80, 80), green, False),
            "80% red": ((200, 75, 75), green, True),
            "change of 0.196": (RED, (150, 95, 95), False),
            "change of 0.204": (RED, (150, 100, 100), True),
            "two reds": (RED, (180, 0, 0), False),
            "red of 0.061": ((70, 0, 0), BLACK, False),
            "red of 0.065": ((72, 0, 0), BLACK, True),
            "blue": ((0, 0, 255), gray(float(LINEAR[255]) * 0.0722), False),
        }
        for name, (first, second, dangerous) in states.items():
            with self.subTest(colors=name):
                parts = find(blinking(plain(first), plain(second), 3, 10), RATE)
                self.assertEqual([part.red for part in parts], [True] * dangerous)

    def test_flashes_add_up_where_the_film_starts_again(self) -> None:
        end = blinking(plain(BLACK), plain(WHITE), 3, 2)
        still = [plain(BLACK)] * 60
        self.assertEqual(find([*still, *end, *still], RATE), [])
        part = self.only([*end, *still, *end])
        self.assertTrue(part.loops)
        self.assertEqual(part.span.last, 84)
        self.assertTrue(all(frame in range(84) for frame in part.frames), part.frames)

    def test_film_shorter_than_a_second_is_seen_in_a_loop(self) -> None:
        self.assertEqual(self.only(blinking(plain(WHITE), plain(BLACK), 3, 1)).flashes, 5)
        self.assertEqual(find([plain(WHITE)], RATE), [])
        self.assertEqual(find([], RATE), [])

    def test_parts_with_a_pause_between_them_are_separate(self) -> None:
        burst = blinking(plain(WHITE), plain(BLACK), 2, 8)
        still = [plain(BLACK)] * 60
        parts = find([*burst, *still, *burst, *still], RATE)
        self.assertEqual([part.span.first for part in parts], [2, 92])

    def test_chosen_frames_show_both_states(self) -> None:
        frames = blinking(plain(WHITE), plain(BLACK), 3, 10)
        shown = [int(frames[number][0, 0, 0]) for number in self.only(frames).frames]
        self.assertEqual(sorted(shown), [0, 0, 255, 255])
        self.assertNotEqual(shown[0], shown[1])

    def test_long_film_is_not_kept_in_memory(self) -> None:
        made: list[weakref.ref[Frame]] = []
        alive: list[int] = []

        def frames() -> Iterator[Frame]:
            for number in range(200):
                picture = plain(WHITE if number % 2 else BLACK)
                made.append(weakref.ref(picture))
                alive.append(sum(reference() is not None for reference in made))
                yield picture

        self.assertEqual(self.only(frames()).flashes, 15)
        self.assertLess(max(alive), RATE + 5)


@unittest.skipUnless(HAS_NUMPY, "numpy is not installed")
class FileTests(unittest.TestCase):
    def setUp(self) -> None:
        self.film = Path(self.enterContext(tempfile.TemporaryDirectory())) / "film.mp4"

    def test_missing_film_and_missing_tools_are_named(self) -> None:
        with self.assertRaisesRegex(FileNotFoundError, r"there is no film .*film\.mp4"):
            flashing.measure(self.film)
        self.film.write_bytes(b"film")
        with (
            mock.patch("shutil.which", return_value=None),
            self.assertRaisesRegex(RuntimeError, "ffmpeg and ffprobe not found"),
        ):
            flashing.measure(self.film)

    def test_films_with_the_same_name_and_another_ending_share_no_results(self) -> None:
        films = [self.film.with_name(name) for name in ("film.mp4", "film.mov", "film.mkv", "film.mov.mp4", "film")]
        for place in (flashing.frames_folder, flashing.softened_file):
            with self.subTest(place=place.__name__):
                self.assertEqual(len({place(film) for film in films}), len(films))

    def test_copy_keeps_aac_and_turns_other_sound_into_aac(self) -> None:
        sounds: dict[str, list[str]] = {
            "aac\n": ["copy"],
            "pcm_u8\n": ["aac"],
            "aac\r\nvorbis\r\n": ["copy", "aac"],
            "": [],
        }
        commands: list[list[str]] = []

        def tool(command: list[str], **_: object) -> CompletedProcess[bytes]:
            commands.append(command)
            if command[0] == "ffmpeg":
                Path(command[-1]).touch()
            return CompletedProcess(command, 0, answer.encode(), b"")

        check = flashing.Check(self.film, Clip("film.mp4", 720, 1280, 4, 30, None), ())
        for answer, expected in sounds.items():
            with self.subTest(sounds=answer), mock.patch("subprocess.run", side_effect=tool):
                self.assertTrue(flashing.soften(check).is_file())
                command = commands[-1]
                chosen = {name: value for name, value in pairwise(command) if name.startswith("-c:a")}
                self.assertEqual(chosen, {f"-c:a:{number}": codec for number, codec in enumerate(expected)})

    def test_old_frames_are_removed_and_other_files_stay(self) -> None:
        folder = flashing.frames_folder(self.film)
        folder.mkdir()
        old, own = folder / "flash-001.000s.jpg", folder / "notes.txt"
        old.touch()
        own.touch()
        flashing.remove_frames(self.film)
        self.assertEqual(list(folder.iterdir()), [own])
        own.unlink()
        flashing.remove_frames(self.film)
        self.assertFalse(folder.exists())
        flashing.remove_frames(self.film)


if __name__ == "__main__":
    unittest.main()
