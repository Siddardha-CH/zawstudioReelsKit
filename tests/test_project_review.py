import contextlib
import json
import math
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from reelskit.delivery.footage import Clip
from reelskit.delivery.profiles import VERTICAL
from reelskit.delivery.review_page import SCENE_TEXT_LENGTH, Check, Part
from reelskit.project import review
from reelskit.project.config import default_config
from reelskit.project.review import MAX_STEPS, collect, film_id, parts, steps
from reelskit.sound.loudness import Loudness, NoSoundTrackError
from reelskit.standards import MAX_DURATION_S
from support import scene, touch


def clip(duration: float = 4, width: int = 720, height: int = 1280) -> Clip:
    return Clip("reel.mp4", width, height, duration, 30, None)


class ProjectReviewTests(unittest.TestCase):
    def setUp(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(contextlib.chdir(root))
        self.project = Path("reel")
        self.film = touch(self.project / "out" / "reel.mp4", b"film")
        self.write("reel.json", default_config("reel") | {"duration_s": 4})

    def write(self, name: str, content: dict[str, Any]) -> None:
        touch(self.project / "data" / name, json.dumps(content).encode())

    def write_film(self, *scenes: dict[str, Any], **changes: Any) -> None:
        film = {"duration_s": 4, "size": [1080, 1920], "background": "#000000", "font": "Main.ttf"}
        self.write("film.json", film | {"scenes": list(scenes)} | changes)

    def write_captions(self, *captions: tuple[float, float, str]) -> None:
        names = ("start", "end", "text")
        self.write("captions.json", {"captions": [dict(zip(names, item, strict=True)) for item in captions]})

    def checks(self, sound: float | Exception = -14, **changes: Any) -> dict[str, Check]:
        measured = sound if isinstance(sound, Exception) else [Loudness(sound, 0, 0, 0, 0)]
        with mock.patch.object(review, "analyse", side_effect=measured):
            page, _ = collect(self.project, "reel", self.film, clip(**changes), VERTICAL)
        return {check.name: check for check in page.checks}

    def test_scenes_are_shown_after_their_text_appears(self) -> None:
        self.write_film(
            scene(start=0, end=2, text="One\ntwo", fade_s=0.3), scene(start=2, end=2.4), scene(start=5, end=6)
        )
        self.write_captions((0, 2, "caption"))
        expected = (Part(1, 0, 2, "One two", 0.3), Part(2, 2, 2.4, "A", 2.2))
        self.assertEqual(parts(self.project, 4, VERTICAL), ("scene", expected))

    def test_long_text_of_a_scene_is_cut(self) -> None:
        self.write_film(scene(end=4, text="word " * 100))
        self.assertEqual(len(parts(self.project, 4, VERTICAL)[1][0].text), SCENE_TEXT_LENGTH)

    def test_animation_uses_its_captions_and_joins_single_words(self) -> None:
        self.write("motion.json", {"page": "film/index.html", "duration": 6})
        self.write_captions(
            (0, 1, "one"), (1, 1.6, "two"), (1.6, 3, "three"), (3, 5, "four"), (5, 9, "five"), (7, 9, "six")
        )
        kind, found = parts(self.project, 6, VERTICAL)
        self.assertEqual(kind, "caption")
        self.assertEqual(
            [(part.number, part.start, part.end, part.text) for part in found],
            [(1, 0, 1.6, "one two"), (3, 1.6, 5, "three four"), (5, 5, 6, "five")],
        )

    def test_film_without_scenes_is_cut_into_equal_steps(self) -> None:
        self.write("motion.json", {"page": "film/index.html", "duration": 4})
        kind, found = parts(self.project, 4, VERTICAL)
        self.assertEqual((kind, [(part.start, part.end) for part in found]), ("part", [(0, 1), (1, 2), (2, 3), (3, 4)]))
        for duration in (0.5, 3, 12, 12.03, 47.9, 60, MAX_DURATION_S, MAX_DURATION_S + 1):
            with self.subTest(duration=duration):
                found = steps(duration)
                self.assertLessEqual(len(found), MAX_STEPS)
                self.assertEqual((found[0].start, found[-1].end), (0, duration))
                self.assertTrue(all(part.start <= part.shown < part.end for part in found))

    def test_film_of_another_length_gets_equal_steps(self) -> None:
        self.write_film(scene(end=4))
        with mock.patch.object(review, "analyse", side_effect=NoSoundTrackError):
            preview, _ = collect(self.project, "reel", self.film, clip(2), VERTICAL)
            whole, _ = collect(self.project, "reel", self.film, clip(4.1), VERTICAL)
        self.assertEqual((preview.kind, whole.kind), ("part", "scene"))
        length = next(check for check in preview.checks if check.name == "Length")
        self.assertEqual((length.result, length.ok), ("the film lasts 2.0 s and the project says 4 s", False))

    def test_good_film_passes_every_check(self) -> None:
        found = self.checks()
        self.assertEqual({name for name, check in found.items() if not check.ok}, set())
        self.assertEqual(found["Picture"].result, "720 x 1280, 30 frames per second")
        self.assertEqual(found["Sound"].result, "loudness -14.0 LUFS, the target is -14 LUFS")

    def test_wrong_film_is_explained(self) -> None:
        self.assertIn("vertical 9:16", self.checks(width=1280, height=720)["Picture"].result)
        self.assertFalse(self.checks(-22)["Sound"].ok)
        self.assertEqual(self.checks(-math.inf)["Sound"], Check("Sound", "the sound track is silent", False))
        self.write("reel.json", default_config("reel") | {"duration_s": 4, "platform": "instagram"})
        with mock.patch.object(Path, "stat", return_value=mock.Mock(st_size=int(999e6), st_mode=0o100644)):
            self.assertFalse(review._file_size(self.project, self.film).ok)

    def test_missing_sound_is_wrong_only_when_the_project_has_sound(self) -> None:
        self.assertTrue(self.checks(NoSoundTrackError())["Sound"].ok)
        self.write("motion.json", {"page": "film/index.html", "duration": 4, "score": "film/score.py"})
        self.assertFalse(self.checks(NoSoundTrackError())["Sound"].ok)
        (self.project / "data" / "motion.json").unlink()
        sound = {"file": "track.wav"}
        for sounds in ({"audio": sound}, {"voice": sound, "music": sound}, {"tracks": [sound | {"role": "effect"}]}):
            self.write_film(scene(), **sounds)
            with self.subTest(sounds=sounds.keys()):
                self.assertFalse(self.checks(NoSoundTrackError())["Sound"].ok)

    def test_page_only_counts_the_messages_for_the_author(self) -> None:
        self.write_film(scene(end=4), font="work/clients/private-name/Main.ttf", background="blue")
        self.write("captions.json", {"captions": [{"start": 0, "end": 9, "text": "late"}]})
        with mock.patch.object(review, "analyse", side_effect=NoSoundTrackError):
            page, problems = collect(self.project, "reel", self.film, clip(), VERTICAL)
        self.assertTrue(any("private-name" in problem for problem in problems), problems)
        result = page.checks[-1]
        self.assertFalse(result.ok)
        self.assertNotIn("private-name", str(page))
        self.assertEqual(result.result, f"problems: {len(problems)}, the author of the film has the list")

    def test_hints_for_the_author_are_not_problems_for_the_client(self) -> None:
        hints = ["Logo: run `reels brand`", "Text: too small"]
        with (
            mock.patch.object(review, "warnings", return_value=hints),
            mock.patch.object(review, "analyse", side_effect=NoSoundTrackError),
        ):
            page, messages = collect(self.project, "reel", self.film, clip(), VERTICAL)
        self.assertEqual(messages, hints)
        self.assertEqual(page.checks[-1].result, "no problems, hints for the author of the film: 2")
        self.assertTrue(page.checks[-1].ok)

    def test_film_id_changes_with_the_film(self) -> None:
        before = film_id(self.film)
        self.film.write_bytes(b"other film")
        self.assertEqual((len(before), before == film_id(self.film)), (12, False))


if __name__ == "__main__":
    unittest.main()
