import unittest
from collections.abc import Mapping
from dataclasses import replace
from fractions import Fraction
from pathlib import Path
from typing import Any
from unittest import mock

from reelskit import standards
from reelskit.delivery import scene_grades
from reelskit.delivery.recording import Recording
from reelskit.delivery.scene_grades import GradedScene, grade, grade_scenes
from reelskit.delivery.scene_measures import Measures
from reelskit.delivery.scenes import Scene
from reelskit.film.clips import Source
from reelskit.sound.bands import Bands

VOICE = Bands(speech=-20, noise=-55, low=-60, deep=-80)
CLEAR = Measures(dark=8, bright=75, edge=4.5, shake=0.2, sound=VOICE)
TALK = Recording(Source(Path("talk.mp4"), (720, 1280), 60.0, has_sound=True), (720, 1280), Fraction(30), 2)


def graded(**changes: Any) -> GradedScene:
    return grade(Scene(1, "video/talk.mp4", 0, 4), replace(CLEAR, **changes))


def heard(**changes: Any) -> GradedScene:
    return graded(sound=replace(VOICE, **changes))


class GradeTests(unittest.TestCase):
    def test_clear_scene_is_good(self) -> None:
        for scene in (graded(), graded(sound=None), graded(shake=None)):
            self.assertEqual((scene.grade, scene.flaws, scene.summary), ("good", (), "good"))

    def test_light(self) -> None:
        self.assertEqual((standards.DARK_SCENE_LIGHT, standards.TOO_DARK_SCENE_LIGHT), (30, 18))
        summaries = {30: "good", 29: "fair: dark", 19: "fair: dark", 18: "poor: too dark", 0: "poor: too dark"}
        self.assertEqual({light: graded(bright=light).summary for light in summaries}, summaries)
        self.assertEqual(str(graded(bright=12.3).flaws[0]), "too dark (bright parts at 12 %)")

    def test_white_page_is_never_poor(self) -> None:
        self.assertEqual(standards.VERY_BRIGHT_SCENE_LIGHT, 60)
        summaries = {59: "good", 60: "fair: very bright", 100: "fair: very bright"}
        self.assertEqual({light: graded(dark=light, bright=100).summary for light in summaries}, summaries)

    def test_sharpness(self) -> None:
        self.assertEqual((standards.SOFT_EDGE, standards.BLURRED_EDGE), (7, 9))
        summaries = {
            7: "good",
            7.1: "fair: soft",
            8.9: "fair: soft",
            9: "poor: out of focus",
            None: "poor: no clear edges",
        }
        self.assertEqual({edge: graded(edge=edge).summary for edge in summaries}, summaries)
        self.assertEqual(str(graded(edge=11.26).flaws[0]), "out of focus (edges 11.3 pixels wide)")

    def test_shake(self) -> None:
        self.assertEqual((standards.UNSTEADY_CAMERA, standards.SHAKY_CAMERA), (1, 2))
        summaries = {1: "good", 1.1: "fair: unsteady", 1.9: "fair: unsteady", 2: "poor: shaky", 9: "poor: shaky"}
        self.assertEqual({shake: graded(shake=shake).summary for shake in summaries}, summaries)

    def test_background(self) -> None:
        self.assertEqual((standards.MIN_SPEECH_OVER_NOISE_DB, standards.QUIET_SCENE_DB), (15, -45))
        summaries = {-35: "good", -34: "fair: loud background", -20: "fair: loud background"}
        self.assertEqual({noise: heard(noise=noise).summary for noise in summaries}, summaries)
        self.assertEqual(heard(speech=-46, noise=-46).grade, "good")
        self.assertEqual(str(heard(noise=-26).flaws[0]), "loud background (quiet moments -26 dB, loud ones -20 dB)")

    def test_wind_is_told_from_music(self) -> None:
        self.assertEqual((standards.MIN_SPEECH_OVER_LOW_TONES_DB, standards.QUIET_LOW_TONES_DB), (12, -50))
        self.assertEqual(standards.WIND_DEEP_TONES_DB, 20)
        self.assertEqual(heard(low=-32, deep=-35).grade, "good")
        self.assertEqual(heard(low=-31, deep=-51).summary, "fair: loud wind or rumble")
        self.assertEqual(heard(low=-31, deep=-52).grade, "good")
        self.assertEqual(heard(speech=-60, noise=-80, low=-51, deep=-52).grade, "good")

    def test_sound_alone_is_never_poor(self) -> None:
        scene = heard(noise=-20, low=0, deep=-1)
        self.assertEqual(scene.summary, "fair: loud wind or rumble, loud background")

    def test_every_reason_has_a_number(self) -> None:
        silent = Bands(speech=-20, noise=-20, low=-5, deep=-6)
        flaws = [
            *grade(Scene(1, "a.mp4", 0, 4), Measures(dark=2, bright=9, edge=None, shake=3, sound=silent)).flaws,
            *graded(dark=70, edge=8).flaws,
        ]
        self.assertEqual(len(flaws), 7)
        for flaw in flaws:
            self.assertRegex(str(flaw), r"^[a-z ]+ \(.*\d.*\)$")


class OrderTests(unittest.TestCase):
    def test_best_scene_comes_first_and_similar_ones_keep_their_order(self) -> None:
        measures: Mapping[int, Measures | None] = {
            1: None,
            2: replace(CLEAR, bright=5),
            3: replace(CLEAR, sound=replace(VOICE, noise=-22)),
            4: CLEAR,
            5: replace(CLEAR, edge=7.4),
            6: replace(CLEAR, edge=9),
            7: replace(CLEAR, dark=9, shake=0.4),
            8: replace(CLEAR, sound=replace(VOICE, noise=-22.1)),
        }
        scenes = [Scene(number, "video/talk.mp4", number, number + 1) for number in measures]
        with mock.patch.object(scene_grades, "measure_scene", lambda _, scene: measures[scene.number]):
            ordered = grade_scenes(scenes, {"video/talk.mp4": TALK})
        grades = [(scene.scene.number, scene.grade) for scene in ordered]
        best, fair = [(4, "good"), (7, "good")], [(3, "fair"), (8, "fair"), (5, "fair")]
        self.assertEqual(grades, [*best, *fair, (6, "poor"), (2, "poor"), (1, "not graded")])


if __name__ == "__main__":
    unittest.main()
