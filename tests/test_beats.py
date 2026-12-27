import contextlib
import importlib.util
import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from reelskit.cli.app import main
from reelskit.project import beats
from reelskit.project.beats import BeatFile, Music
from reelskit.sound.in_place import IN_PLACE
from support import scene, touch

HAS_SOUND = all(importlib.util.find_spec(name) for name in ("numpy", "scipy"))

if HAS_SOUND:
    import numpy as np

    from reelskit.sound import mix, synth
    from reelskit.sound.beats import MIN_CONFIDENCE, RATE, NoBeatError, find_beats, halved, read_mono, strongest_beat

SCORE = b"""
from reelskit.sound import mix, synth


def compose():
    bus = mix.Bus(8)
    for beat in range(16):
        bus.add(synth.kick(), beat * 0.5)
    return bus.data
"""


def drums(tempo: float, seconds: float, swing: float = 0.5, first: float = 0) -> Any:
    """Kick, clap and hi-hat. ``swing`` is the place of the second hi-hat between two beats."""
    rng, beat = np.random.default_rng(3), 60 / tempo
    bus = mix.Bus(seconds)
    for index in range(int((seconds - first) / beat) + 1):
        at = first + index * beat
        bus.add(synth.clap(rng) if index % 2 else synth.kick(), at, 0.8)
        bus.add(synth.hat(rng), at, 0.25)
        bus.add(synth.hat(rng), at + swing * beat, 0.18)
    return halved(bus.data)


def clicks(tempo: float, seconds: float) -> Any:
    """Hits that are at their loudest in the first millisecond, the first one at 0.0 s."""
    hit, samples = np.sin(np.arange(1200) / 4) * np.exp(-np.arange(1200) / 400), np.zeros(round(seconds * RATE))
    for at in np.arange(0, seconds - 0.1, 60 / tempo):
        samples[round(at * RATE) :][:1200] += hit
    return samples


def melody(tempo: float, seconds: float) -> Any:
    """Long chords, bass and plucks between the beats, without drums."""
    rng, half = np.random.default_rng(3), 30 / tempo
    bus = mix.Bus(seconds)
    for bar in range(int(seconds / half / 8) + 1):
        start, chord = bar * 8 * half, ((57, 60, 64), (53, 57, 60), (48, 55, 64), (55, 59, 62))[bar % 4]
        for step, volume in ((0, 0.5), (2, 0.25), (3, 0.5), (4, 0.25), (6, 0.5), (7, 0.25)):
            bus.add(synth.pluck(chord[step % 3] + 12), start + step * half, volume)
        for step in (0, 4):
            bus.add(synth.fm_bass(chord[0] - 24, half * 1.8), start + step * half, 0.4)
        pad = synth.supersaw(list(chord), 8 * half, rng) * synth.gate(8 * half, 0.05, 0.3)[:, None]
        bus.add(pad, start, 0.1)
    return halved(bus.data)


@unittest.skipUnless(HAS_SOUND, "numpy and scipy are not installed")
class DetectorTests(unittest.TestCase):
    def test_tempo_and_beats_of_known_tracks_are_found(self) -> None:
        tracks = {
            "drums": (92, drums(92, 12)),
            "syncopated melody": (120, melody(120, 12)),
            "swing": (140, drums(140, 12, swing=0.67)),
            "tempo between whole numbers": (97.3, drums(97.3, 12)),
        }
        for name, (tempo, samples) in tracks.items():
            with self.subTest(name):
                found = find_beats(samples)
                self.assertAlmostEqual(found.bpm, tempo, delta=0.3)
                self.assertGreater(found.confidence, MIN_CONFIDENCE)
                for beat in 60 / tempo * np.arange(1, 11 * tempo // 60):
                    self.assertLess(min(abs(time - beat) for time in found.times), 0.02)

    def test_sound_without_a_beat_gives_no_tempo(self) -> None:
        rng, moments = np.random.default_rng(5), np.arange(10 * RATE) / RATE
        sounds = {
            "no clear beat (confidence 0.": rng.normal(0, 0.1, 10 * RATE),
            "the sound is silent": np.zeros(10 * RATE),
            "no hits that stand out": np.sin(2 * np.pi * 220 * moments),
            "only 2.0 s of sound, and a beat needs at least 5 s": drums(120, 2),
        }
        for message, samples in sounds.items():
            with self.subTest(message), self.assertRaises(NoBeatError) as caught:
                find_beats(samples)
            self.assertIn(message, str(caught.exception))

    def test_silence_around_the_music_has_no_beats(self) -> None:
        samples = np.concatenate([drums(120, 9, first=3), np.zeros(3 * RATE)])
        times = find_beats(samples).times
        self.assertAlmostEqual(times[0], 3, delta=0.02)
        self.assertLess(times[-1], 9.1)

    def test_hit_at_the_very_start_is_a_beat(self) -> None:
        for tempo in (90, 100, 120, 128):
            for silence in (0, 0.03, 0.08):
                with self.subTest(tempo=tempo, silence=silence):
                    found = find_beats(np.concatenate([np.zeros(round(silence * RATE)), clicks(tempo, 8)]))
                    self.assertAlmostEqual(found.times[0], silence, delta=0.011 if silence else 0)
                    self.assertAlmostEqual(found.times[1], silence + 60 / tempo, delta=0.011)
                    self.assertEqual(len(found.accents), len(found.times))

    def test_music_cut_between_two_beats_has_none_at_the_start(self) -> None:
        song = melody(120, 12)
        for cut in (4.05, 4.1, 4.15, 4.25, 4.35):
            with self.subTest(cut):
                self.assertAlmostEqual(find_beats(song[round(cut * RATE) :]).times[0], 4.5 - cut, delta=0.025)

    def test_bar_starts_at_the_strongest_bass(self) -> None:
        self.assertEqual(strongest_beat((0.1, 0.2, 0.9, 0.3, 0.1, 0.8, 0.9), 4), 2)
        self.assertEqual(strongest_beat((0.1, 0.9), 4), 1)

    def test_only_the_sound_of_a_video_follows_its_time_stamps_as_in_a_render(self) -> None:
        answer = subprocess.CompletedProcess([], 0, np.zeros(4, "<f4").tobytes(), b"")
        self.enterContext(mock.patch("shutil.which", return_value="ffmpeg"))
        self.enterContext(mock.patch.object(Path, "is_file", return_value=True))
        process = self.enterContext(mock.patch("subprocess.run", return_value=answer))
        for name, first in (("take 1.MOV", IN_PLACE), ("song.mp3", "atrim=start=2:duration=3")):
            with self.subTest(name):
                read_mono(Path(name), 2, 3)
                command = process.call_args.args[0]
                self.assertTrue(command[command.index("-af") + 1].startswith(f"{first},"))

    def test_file_that_cannot_be_read_is_named(self) -> None:
        with self.assertRaisesRegex(FileNotFoundError, r"the file does not exist: song\.mp3"):
            read_mono(Path("song.mp3"), 0, 10)
        with mock.patch("shutil.which", return_value=None), self.assertRaisesRegex(RuntimeError, "ffmpeg was not"):
            read_mono(Path(__file__), 0, 10)


class ProjectTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(contextlib.chdir(self.enterContext(tempfile.TemporaryDirectory())))
        self.project = Path("work/projects/demo")
        self.write("film.json", {})

    def write(self, name: str, content: dict[str, Any]) -> None:
        touch(self.project / "data" / name, json.dumps(content).encode())


class BeatFileTests(ProjectTestCase):
    def test_file_has_only_the_agreed_fields(self) -> None:
        content = BeatFile("song.mp3", 120.0, (0.5, 1.0), (0.5,), 2.5)
        beats.save(self.project, content)
        saved = json.loads(beats.path_of(self.project).read_text(encoding="utf-8"))
        agreed = {"file": "song.mp3", "bpm": 120.0, "beats": [0.5, 1.0], "bars": [0.5]}
        self.assertEqual(saved, agreed | {"start_s": 2.5, "at": 0})
        self.assertEqual(beats.load(self.project), content)
        self.write("beats.json", agreed)
        self.assertIsNone(beats.load(self.project).start_s)

    def test_mistakes_in_the_file_are_explained(self) -> None:
        with self.assertRaisesRegex(FileNotFoundError, "find the beats first: reels beats "):
            beats.load(self.project)
        valid = {"file": "song.mp3", "bpm": 120, "beats": [0.5, 1], "bars": []}
        for change, message in (
            ({"beats": []}, "beats is empty"),
            ({"beats": [1, 0.5]}, "must grow"),
            ({"bars": [1, 1]}, "must grow"),
            ({"beats": ["1"]}, "beats"),
        ):
            self.write("beats.json", valid | change)
            with self.subTest(change), self.assertRaisesRegex(ValueError, message):
                beats.load(self.project)

    def test_music_comes_from_the_film_file(self) -> None:
        song, voice = {"file": "song.mp3", "start_s": 2}, {"file": "voice.wav"}
        for film, music in (
            ({}, None),
            ({"audio": song}, Music("song.mp3", 2)),
            ({"voice": voice, "music": song}, Music("song.mp3", 2)),
            ({"voice": voice}, None),
        ):
            self.write("film.json", film)
            with self.subTest(film):
                self.assertEqual(beats.film_music(self.project), music)
        self.write("motion.json", {"page": "film/film.html", "duration": 8, "score": "film/score.py"})
        self.assertEqual(beats.film_music(self.project), Music("film/score.py"))

    def test_music_in_tracks_starts_at_its_own_time(self) -> None:
        film = {"duration_s": 8, "size": [1080, 1920], "background": "#000000", "font": "Main.ttf"}
        film["scenes"] = [scene(), scene(start=2.01, end=8, name="menu")]
        song, bell = {"file": "song.mp3", "role": "music", "start_s": 2}, {"file": "bell.wav", "role": "effect"}
        for tracks, music in (
            ([], None),
            ([bell], None),
            ([bell, song | {"at": 1.5}, song], Music("song.mp3", 2, 1.5)),
            ([song | {"at": -1, "scene": "menu"}], Music("song.mp3", 2, 61 / 30 - 1)),
        ):
            self.write("film.json", film | {"tracks": tracks})
            with self.subTest(tracks):
                self.assertEqual(beats.film_music(self.project), music)
        self.write("film.json", film | {"audio": {"file": "other.mp3"}, "tracks": [bell]})
        self.assertEqual(beats.film_music(self.project), Music("other.mp3"))


@unittest.skipUnless(HAS_SOUND, "numpy and scipy are not installed")
class CommandTests(ProjectTestCase):
    song: Any

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls.song = melody(120, 12)

    def setUp(self) -> None:
        super().setUp()
        self.read = self.enterContext(mock.patch("reelskit.sound.beats.read_mono", return_value=self.song))
        self.film: dict[str, Any] = {
            "duration_s": 8,
            "fps": 30,
            "size": [1080, 1920],
            "background": "#000000",
            "font": "Main.ttf",
            "scenes": [scene()],
            "audio": {"file": "song.mp3", "start_s": 4},
        }
        self.write("film.json", self.film)

    def beats(self, *options: str, code: int = 0) -> str:
        with contextlib.redirect_stdout(io.StringIO()) as output, contextlib.redirect_stderr(output):
            self.assertEqual(main(["beats", str(self.project), *options]), code, output.getvalue())
        return output.getvalue()

    def saved(self) -> BeatFile:
        return beats.load(self.project)

    def test_beats_of_the_film_are_printed_and_saved(self) -> None:
        output = self.beats()
        self.read.assert_called_once_with(Path("song.mp3"), 4, beats.CONTEXT_S)
        for part in ("song.mp3, from 4 to 12 s", "tempo: 120.0 BPM, confidence 0.", "bars: a guess with 4 beats"):
            self.assertIn(part, output)
        content = self.saved()
        self.assertEqual((content.file, round(content.bpm), len(content.beats)), ("song.mp3", 120, 16))
        self.assertEqual(content.start_s, 4)
        self.assertLess(content.beats[-1], 8)
        for bar, second in zip(content.bars, (0, 2, 4, 6), strict=True):
            self.assertAlmostEqual(bar, second, delta=0.02)

    def test_first_bar_and_its_length_can_be_chosen(self) -> None:
        output = self.beats("--first-bar", "3.4", "--beats-per-bar", "3")
        self.assertNotIn("guess", output)
        for bar, second in zip(self.saved().bars, (0.5, 2, 3.5, 5, 6.5), strict=True):
            self.assertAlmostEqual(bar, second, delta=0.02)
        self.assertIn("8", self.beats("--first-bar", "9", code=2))

    def test_track_that_ends_before_the_film_is_reported(self) -> None:
        self.read.return_value = self.song[: 6 * RATE]
        self.assertIn("[WARN] the music is 2.0 s shorter than the film and does not repeat", self.beats())
        self.assertLess(self.saved().beats[-1], 6.1)

    def test_beats_of_a_later_track_are_seconds_of_the_film(self) -> None:
        track = {"file": "song.mp3", "role": "music", "at": 1.25}
        del self.film["audio"]
        self.write("film.json", self.film | {"tracks": [track]})
        output = self.beats("--first-bar", "2.3")
        self.assertIn("music: song.mp3, from 0 to 6.8 s, starts at 1.25 s of the film", output)
        content = self.saved()
        self.assertEqual((content.start_s, content.at), (0, 1.25))
        for beat, second in zip(content.beats[:3], (1.25, 1.75, 2.25), strict=True):
            self.assertAlmostEqual(beat, second, delta=0.03)
        self.assertAlmostEqual(content.bars[0], 2.25, delta=0.03)
        self.assertLess(content.beats[-1], 8)
        self.assertNotIn("beats.json counts", self.beats("--snap"))
        self.write("film.json", self.film | {"tracks": [track | {"at": 2}]})
        moved = "beats.json counts song.mp3 from second 1.25 of the film, but it starts at 2 s: run `reels beats "
        self.assertIn(moved, self.beats("--snap"))

    def test_other_file_is_read_from_its_start(self) -> None:
        self.beats("other.wav")
        self.read.assert_called_with(Path("other.wav"), 0, beats.CONTEXT_S)
        self.beats("song.mp3")
        self.read.assert_called_with(Path("song.mp3"), 4, beats.CONTEXT_S)

    def test_score_of_an_animated_film_is_used(self) -> None:
        self.write("motion.json", {"page": "film/film.html", "duration": 6, "score": "score.py"})
        touch(Path("score.py"), SCORE)
        self.assertIn("score.py, from 0 to 6 s", self.beats())
        self.assertAlmostEqual(self.saved().bpm, 120, delta=0.3)
        self.assertEqual(self.saved().file, "score.py")
        self.read.assert_not_called()

    def test_music_of_a_score_with_separate_sounds_is_used(self) -> None:
        self.write("motion.json", {"page": "film/film.html", "duration": 6, "score": "score.py"})
        sounds = b"return {'effect': synth.kick(), 'music': bus.data}"
        touch(Path("score.py"), SCORE.replace(b"return bus.data", sounds))
        self.assertIn("score.py, from 0 to 6 s", self.beats())
        self.assertAlmostEqual(self.saved().bpm, 120, delta=0.3)
        touch(Path("score.py"), SCORE.replace(b"return bus.data", b"return {'drums': bus.data}"))
        self.assertIn("a dictionary can hold only 'voice', 'music' and 'effect', not 'drums'", self.beats(code=2))

    def test_nothing_is_saved_without_a_beat(self) -> None:
        self.read.return_value = np.zeros(10 * RATE)
        self.assertIn("song.mp3: the sound is silent", self.beats(code=2))
        self.write("film.json", {name: value for name, value in self.film.items() if name != "audio"})
        self.assertIn("has no music of its own, name a file: reels beats ", self.beats(code=2))
        self.assertFalse(beats.path_of(self.project).exists())


class RequirementTests(ProjectTestCase):
    def test_missing_packages_projects_and_options_are_explained(self) -> None:
        errors = self.enterContext(contextlib.redirect_stderr(io.StringIO()))
        with mock.patch("importlib.util.find_spec", return_value=None):
            self.assertEqual(main(["beats", str(self.project), "song.mp3"]), 2)
        self.assertEqual(main(["beats", "work/projects/none"]), 2)
        self.assertEqual(main(["beats", str(self.project), "--yes"]), 2)
        self.assertIn("missing packages: numpy, scipy. Run: python -m pip install ", errors.getvalue())
        self.assertIn("no such project: ", errors.getvalue())
        self.assertIn("--limit and --yes work only together with --snap", errors.getvalue())

    @unittest.skipUnless(HAS_SOUND, "numpy and scipy are not installed")
    def test_length_of_the_film_is_needed(self) -> None:
        with self.assertRaisesRegex(ValueError, "no length of the film in .+ reels check "):
            beats.find(self.project)


if __name__ == "__main__":
    unittest.main()
