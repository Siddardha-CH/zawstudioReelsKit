import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from subprocess import CompletedProcess
from typing import Any
from unittest import mock

from reelskit.delivery.profiles import Zones
from reelskit.film.sheet import contact_sheet, review_frames
from reelskit.film.spec import FilmSpec
from support import film_spec, scene

LIMIT = 24


def film_of(count: int) -> FilmSpec:
    """Return a film of scenes that follow each other, one second each."""
    return film_spec(duration_s=count, scenes=[scene(start=second, end=second + 1) for second in range(count)])


class ReviewFramesTests(unittest.TestCase):
    def test_scene_is_shown_after_its_fade_in_the_middle_and_at_its_end(self) -> None:
        self.assertEqual(review_frames(film_spec(), LIMIT), [12, 59, 119, 132, 209, 299])

    def test_fade_moves_the_frames_but_never_out_of_the_scene(self) -> None:
        for changes, expected in (
            ({"fade_s": 0}, [0, 29, 59]),
            ({"fade_s": 1.5}, [45, 59]),
            ({"fade_s": 2}, [59]),
            ({"end": 0.2}, [5]),
            ({"end": 0.01, "fade_s": 0}, [0]),
        ):
            with self.subTest(changes=changes):
                self.assertEqual(review_frames(film_spec(scenes=[scene(**changes)]), LIMIT), expected)

    def test_scene_with_several_texts_is_shown_after_the_last_fade(self) -> None:
        late = {"text": "B", "start": 1, "fade_s": 0.5}
        for texts, expected in (
            ([{"text": "A"}, late], [45, 59]),
            ([late, {"text": "A", "fade_s": 0}], [45, 59]),
            ([{"text": "A"}, {"text": "B", "start": 1.9}], [59]),
        ):
            with self.subTest(texts=texts):
                film = film_spec(scenes=[{"start": 0, "end": 2, "texts": texts}])
                self.assertEqual(review_frames(film, LIMIT), expected)

    def test_scene_with_only_a_clip_is_shown_from_its_first_frame(self) -> None:
        film = film_spec(scenes=[{"start": 1, "end": 2, "clip": {"file": "clip.mp4"}}])
        self.assertEqual(review_frames(film, LIMIT), [30, 44, 59])

    def test_overlapping_scenes_give_sorted_frames_without_duplicates(self) -> None:
        scenes = [scene(start=2, end=4), scene(end=4, fade_s=0), scene(end=4, fade_s=0)]
        self.assertEqual(review_frames(film_spec(scenes=scenes), LIMIT), [0, 59, 72, 89, 119])

    def test_scene_between_two_frames_is_left_out(self) -> None:
        scenes = [scene(fade_s=0), scene(start=2.001, end=2.01)]
        self.assertEqual(review_frames(film_spec(scenes=scenes), LIMIT), [0, 29, 59])

    def test_last_frame_is_a_frame_of_the_film(self) -> None:
        spec = film_spec(duration_s=4.01, scenes=[scene(end=4.01, fade_s=0)])
        self.assertEqual(review_frames(spec, LIMIT), [0, 59, 119])

    def test_many_scenes_get_fewer_frames_each(self) -> None:
        for count, expected in ((8, 24), (9, 18), (12, 24), (13, 13), (24, 24), (25, 24), (100, 24)):
            with self.subTest(scenes=count):
                frames = review_frames(film_of(count), LIMIT)
                self.assertEqual(len(frames), expected)
                self.assertEqual(frames, sorted(set(frames)))
                self.assertEqual(len({frame // 30 for frame in frames}), min(count, LIMIT))

    def test_composition_is_shown_at_even_distances(self) -> None:
        spec = FilmSpec.from_dict({"duration_s": 8, "composition": "film/index.html"})
        self.assertEqual(review_frames(spec, LIMIT), list(range(5, 240, 10)))
        self.assertEqual(review_frames(replace(spec, duration_s=0.5), LIMIT), list(range(15)))

    def test_film_without_a_frame_for_any_scene_is_shown_at_even_distances(self) -> None:
        spec = film_spec(duration_s=8, scenes=[scene(start=2.001, end=2.01)])
        self.assertEqual(review_frames(spec, LIMIT), list(range(5, 240, 10)))


class ContactSheetTests(unittest.TestCase):
    def setUp(self) -> None:
        self.out = Path(self.enterContext(tempfile.TemporaryDirectory())) / "out/frames.png"
        self.provider = self.enterContext(mock.patch("reelskit.film.sheet.require_provider")).return_value
        self.provider.name = "ffmpeg"
        self.provider.stills.side_effect = self.draw
        self.ffmpeg = self.enterContext(mock.patch("reelskit.film.sheet.subprocess.run"))
        self.ffmpeg.return_value = CompletedProcess([], 0)

    def draw(self, spec: FilmSpec, root: Path, frames: list[int], folder: Path) -> list[Path]:
        for frame in frames:
            (folder / f"{frame}.png").write_text(f"<{frame}>", encoding="utf-8")
        return [folder / f"{frame}.png" for frame in frames]

    def save(self, frames: list[int], *options: Any) -> list[str]:
        self.assertEqual(contact_sheet(film_spec(), Path(), frames, self.out, *options), self.out)
        command: list[str] = self.ffmpeg.call_args.args[0]
        return command

    def test_each_frame_is_drawn_once_and_shown_in_the_chosen_order(self) -> None:
        command = self.save([30, 5, 30, 12])
        self.assertEqual(self.provider.stills.call_args.args[2], [5, 12, 30])
        self.assertEqual(self.ffmpeg.call_args.kwargs["input"], b"<30><5><30><12>")
        self.assertIn("tile=6x1", " ".join(command))
        self.assertTrue(self.out.parent.is_dir())

    def test_zones_are_shaded_only_when_they_are_given(self) -> None:
        self.assertNotIn("drawbox", " ".join(self.save([5])))
        self.assertIn("drawbox=x=0:y=0:w=iw:h=240", " ".join(self.save([5], Zones(240, 660))))

    def test_missing_picture_and_an_error_of_ffmpeg_stop_the_sheet(self) -> None:
        self.ffmpeg.return_value = CompletedProcess([], 1, stderr=b"no space left")
        with self.assertRaisesRegex(RuntimeError, "ffmpeg failed: no space left"):
            self.save([5])
        self.provider.stills.side_effect = None
        self.provider.stills.return_value = []
        with self.assertRaisesRegex(RuntimeError, "ffmpeg drew 0 of 2 frames"):
            self.save([5, 12])


if __name__ == "__main__":
    unittest.main()
