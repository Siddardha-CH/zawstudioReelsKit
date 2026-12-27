import unittest
from dataclasses import replace
from fractions import Fraction
from pathlib import Path
from unittest import mock

from reelskit.delivery import scene_measures
from reelskit.delivery.camera_shake import PICTURE
from reelskit.delivery.recording import Recording
from reelskit.delivery.scene_measures import LOOKS, Measures, measure_scene
from reelskit.delivery.scenes import Scene
from reelskit.film.clips import Source
from reelskit.sound.bands import Bands

TALK = Recording(Source(Path("talk ż.mp4"), (3840, 2160), 90.0, has_sound=True), (2160, 3840), Fraction(30), 2)
SOUND = Bands(speech=-20, noise=-50, low=-60, deep=-70)
LINES = bytes(PICTURE * 2 * 3)


def looks(*pictures: tuple[int, int, object]) -> str:
    """Return what ffmpeg writes for the dark parts, the bright parts and the edges of every picture."""
    return "".join(
        f"frame:{index} pts:{index} pts_time:{index / 2}\nlavfi.signalstats.YMIN=0\nlavfi.signalstats.YLOW={dark}\n"
        f"lavfi.signalstats.YHIGH={bright}\nlavfi.signalstats.YMAX=255\nlavfi.blur={blur}\n"
        for index, (dark, bright, blur) in enumerate(pictures)
    )


class MeasureTests(unittest.TestCase):
    """The answers of ffmpeg are replaced, so the tests need no other program."""

    def setUp(self) -> None:
        self.answers: dict[str, str] = {}
        self.commands: list[tuple[str, ...]] = []
        self.enterContext(mock.patch.object(scene_measures, "run_ffmpeg", self.run_ffmpeg))
        self.sound = self.enterContext(mock.patch.object(scene_measures, "measure_bands", return_value=SOUND))

    def run_ffmpeg(self, *command: str, folder: Path) -> bytes:
        self.commands.append(command)
        start = command[command.index("-ss") + 1]
        if start not in self.answers:
            raise RuntimeError("ffmpeg failed: Could not open encoder before EOF")
        (folder / LOOKS).write_text(self.answers[start], encoding="utf-8")
        return LINES if self.answers[start] else b""

    def measure(self, start: float, end: float, recording: Recording = TALK) -> Measures | None:
        return measure_scene(recording, Scene(1, "video/talk ż.mp4", start, end))

    def test_usual_values_are_in_percent_and_pixels(self) -> None:
        self.answers["9.999"] = looks((51, 204, 4.5), (0, 255, 9.5), (51, 204, 5))
        self.assertEqual(self.measure(10, 14), Measures(dark=20, bright=80, edge=5, shake=None, sound=SOUND))
        self.sound.assert_called_once_with(TALK.source.file, 9.999, 4)

    def test_picture_is_measured_in_one_size(self) -> None:
        self.answers["0.000"] = looks((0, 255, 4))
        for size, scaled in (((2160, 3840), "1080:1920"), ((640, 360), "1920:1080"), ((2000, 20), "3840:38")):
            self.measure(0, 2, replace(TALK, size=size))
            graph = self.commands[-1][self.commands[-1].index("-filter_complex") + 1]
            self.assertIn(f"scale={scaled},", graph)

    def test_middle_of_a_long_scene_is_measured(self) -> None:
        self.answers["34.999"] = looks((0, 255, 4))
        self.assertIsNotNone(self.measure(0, 90))
        self.assertEqual(self.commands[0][:4], ("-ss", "34.999", "-t", "20.000"))
        self.assertEqual(len(self.commands), 1)

    def test_start_is_measured_when_the_middle_holds_no_new_picture(self) -> None:
        self.answers = {"0.000": looks((0, 255, 4))}
        self.assertIsNotNone(self.measure(0, 90))
        self.answers["34.999"] = ""
        self.assertIsNotNone(self.measure(0, 90))
        self.assertEqual(len(self.commands), 4)

    def test_scene_without_readable_pictures_has_no_measures(self) -> None:
        self.assertIsNone(self.measure(0, 90))
        self.sound.assert_not_called()

    def test_edges_count_only_when_most_pictures_have_them(self) -> None:
        for none in ("nan", "-nan"):
            for blurs, edge in (((none, 6, 6), 6), ((none, none, 6), None), ((none,), None)):
                self.answers["0.000"] = looks(*((0, 255, blur) for blur in blurs))
                measures = self.measure(0, 2)
                assert measures is not None
                with self.subTest(blurs=blurs):
                    self.assertEqual(measures.edge, edge)

    def test_recording_without_sound_is_measured_too(self) -> None:
        self.answers["0.000"] = looks((0, 255, 4))
        measures = self.measure(0, 2, replace(TALK, channels=0))
        self.sound.assert_not_called()
        self.sound.side_effect = RuntimeError("ffmpeg failed")
        damaged = self.measure(0, 2)
        assert measures is not None and damaged is not None
        self.assertEqual((measures.sound, damaged.sound), (None, None))


if __name__ == "__main__":
    unittest.main()
