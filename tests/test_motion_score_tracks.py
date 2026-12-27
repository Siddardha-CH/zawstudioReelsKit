import importlib.util
import tempfile
import unittest
import wave
from pathlib import Path
from subprocess import CompletedProcess
from typing import TYPE_CHECKING, Any
from unittest import mock

from reelskit.film.soundtrack import Track
from reelskit.motion.render import compose_track
from reelskit.motion.spec import MotionSpec
from reelskit.sound.cues import Cue
from reelskit.sound.loudness import Loudness
from support import touch

HAS_SOUND = all(importlib.util.find_spec(name) for name in ("numpy", "scipy"))

if TYPE_CHECKING or HAS_SOUND:
    from reelskit.motion.score_tracks import as_tracks, music_of


@unittest.skipUnless(HAS_SOUND, "numpy and scipy are not installed")
class ScoreTrackTests(unittest.TestCase):
    def test_tracks_keep_the_order_of_the_roles(self) -> None:
        tracks = as_tracks({"effect": [0.1], "voice": [[0.2, 0.3]]})
        self.assertEqual([*tracks], ["voice", "effect"])
        self.assertEqual(tracks["effect"].tolist(), [[0.1, 0.1]])

    def test_wrong_names_and_sounds_are_named(self) -> None:
        for sounds, message in (
            ({}, "can hold only 'voice', 'music' and 'effect', not nothing"),
            ({"music": [0.1], "drums": [0.1]}, "not 'music', 'drums'"),
            ({1: [0.1]}, "not 1"),
            ({"music": []}, "^music: sound is empty$"),
            ({"voice": [0.1], "effect": ["a"]}, "^effect: "),
        ):
            with self.subTest(sounds), self.assertRaisesRegex(ValueError, message):
                as_tracks(sounds)

    def test_beats_are_searched_in_the_music_or_in_everything(self) -> None:
        self.assertEqual(music_of({"music": [0.1], "effect": [0.5, 0.5]}).tolist(), [[0.1, 0.1]])
        both = music_of({"voice": [0.25], "effect": [0.5, 0.5]})
        self.assertEqual(both.tolist(), [[0.75, 0.75], [0.5, 0.5]])


@unittest.skipUnless(HAS_SOUND, "numpy and scipy are not installed")
class ScoreMixTests(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for module in ("tracks", "soundtrack"):
            measured = [Loudness(value, -12, 3, -30, 0) for value in (-20, -14)]
            self.enterContext(mock.patch(f"reelskit.film.{module}.analyse", side_effect=measured))
        self.commands: list[list[str]] = []

    def ffmpeg(self, command: list[str], **_: Any) -> CompletedProcess[str]:
        self.commands.append(command)
        return CompletedProcess(command, 0, "", "")

    def compose(self, result: str | None, *cues: Cue) -> Track:
        touch(self.folder / "score.py", f"def compose():\n    return {result}\n".encode())
        spec = MotionSpec("film.html", 3, score="score.py" if result else None)
        with mock.patch("subprocess.run", side_effect=self.ffmpeg):
            track = compose_track(spec, self.folder, self.folder / "out.wav", cues)
        assert track is not None
        return track

    def first_sample(self, name: str) -> float:
        with wave.open(str(self.folder / name), "rb") as sound:
            width: int = sound.getsampwidth()
            sample = int.from_bytes(sound.readframes(1)[:width], "little", signed=True)
        return float(sample / (1 << (8 * width - 1)))

    def test_one_finished_sound_is_saved_as_it_is(self) -> None:
        track = self.compose("[0.5, -0.25]")
        self.assertEqual((track.file.name, track.role, track.sources, self.commands), ("out.wav", "", (), []))
        self.assertAlmostEqual(self.first_sample("out.wav"), 0.5, places=3)

    def test_dictionary_becomes_one_sound_that_remembers_its_tracks(self) -> None:
        track = self.compose("{'effect': [0.5, 0.5], 'music': [0.25, 0.25]}")
        self.assertEqual((track.file.name, self.commands[-1][-1]), ("out.wav", str(self.folder / "out.wav")))
        louder = "anull,volume=6.0000dB"
        self.assertEqual(
            [(source.role, source.file.name, source.filters) for source in track.sources],
            [("music", "music.wav", louder), ("effect", "effect.wav", louder)],
        )

    def test_cues_without_a_score_are_effects(self) -> None:
        track = self.compose(None, Cue(1, "click"))
        self.assertEqual((track.file.name, self.commands[-1][-1]), ("out.wav", str(self.folder / "out.wav")))
        self.assertEqual(
            [(source.role, source.file.name, source.filters) for source in track.sources],
            [("effect", "out-cues.wav", "anull,volume=6.0000dB")],
        )

    def test_loud_track_lowers_all_of_them_by_the_same_amount(self) -> None:
        self.compose("{'music': [2.0, 2.0], 'voice': [0.5, 0.5]}")
        self.assertAlmostEqual(self.first_sample("music.wav"), 1, places=3)
        self.assertAlmostEqual(self.first_sample("voice.wav"), 0.25, places=3)


if __name__ == "__main__":
    unittest.main()
