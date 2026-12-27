import unittest
import wave
from array import array
from collections.abc import Iterable
from dataclasses import replace
from itertools import pairwise
from math import log10
from pathlib import Path
from subprocess import CompletedProcess
from typing import Any
from unittest import mock

from reelskit import standards
from reelskit.film.ducking import (
    CURVE_FULL,
    CURVE_RATE,
    VOICE_LUFS,
    Layer,
    Mix,
    Pause,
    film_sound,
    gain_curve,
    plan,
    voice_over_music,
)
from reelskit.film.soundtrack import prepare
from reelskit.film.spec import Audio, FilmSpec
from reelskit.sound.loudness import Loudness
from support import film_spec

VOICE, MUSIC = Audio("voice.wav"), Audio("music.wav")


class FakeFfmpeg:
    """Answers like ffprobe and ffmpeg for a 12 s file, and keeps every command."""

    def __init__(self, loudness: dict[str, float], silences: str = "", mix_error: str = "") -> None:
        self.loudness = {"mix.wav": -15.0} | loudness
        self.silences = silences
        self.mix_error = mix_error
        self.commands: list[list[str]] = []
        self.curve = array("h")

    def __call__(self, command: list[str], **_: Any) -> CompletedProcess[str]:
        self.commands.append(command)
        line = " ".join(command)
        if command[0] == "ffprobe":
            return CompletedProcess(command, 0, "index=0\nduration=12.0\n", "")
        if "amix" in line:
            with wave.open(command[command.index("-filter_complex") - 1], "rb") as curve:
                self.curve = array("h", curve.readframes(curve.getnframes()))
            return CompletedProcess(command, int(bool(self.mix_error)), "", self.mix_error)
        if "silencedetect" in line:
            return CompletedProcess(command, 0, "", self.silences)
        file = Path(command[command.index("-i") + 1]).name
        return CompletedProcess(command, 0, "", f"  Integrated loudness:\n    I:   {self.loudness[file]:.1f} LUFS\n")

    def filters(self, name: str) -> list[str]:
        """Return the filters of the commands that use one filter."""
        used = [command[command.index("-af") + 1] for command in self.commands if "-af" in command]
        return [filters for filters in used if name in filters]


def silence(*pauses: tuple[float, float | None]) -> str:
    lines = []
    for start, end in pauses:
        lines.append(f"[silencedetect @ 0x1] silence_start: {start:g}")
        if end is not None:
            lines.append(f"[silencedetect @ 0x1] silence_end: {end:g} | silence_duration: {end - start:g}")
    return "\n".join(lines)


def lowered(pauses: Iterable[Pause], depth: float = 12, duration: float = 10) -> list[float]:
    """Return how many dB the music is lowered in every millisecond."""
    layer = Layer(Path(), VOICE_LUFS, "")
    return [-20 * log10(value / CURVE_FULL) for value in gain_curve(Mix(layer, layer, tuple(pauses), duration, depth))]


class DuckingCase(unittest.TestCase):
    def ffmpeg(self, voice: float = -30, music: float = -8, silences: str = "", mix_error: str = "") -> FakeFfmpeg:
        fake = FakeFfmpeg({"voice.wav": voice, "music.wav": music}, silences, mix_error)
        self.enterContext(mock.patch("subprocess.run", side_effect=fake))
        measured = Loudness(-15, -3, 4, -25, 0.1)
        self.enterContext(mock.patch("reelskit.film.soundtrack.analyse", return_value=measured))
        return fake


class GainCurveTests(unittest.TestCase):
    def test_music_returns_slowly_and_is_low_before_the_voice_starts(self) -> None:
        curve = lowered([(2, 5)])
        for second, expected in ((0, 12), (2, 12), (2.25, 6), (2.5, 0), (4.9, 0), (4.95, 6), (5, 12), (9, 12)):
            with self.subTest(second=second):
                self.assertAlmostEqual(curve[round(second * CURVE_RATE)], expected, delta=0.01)

    def test_volume_never_jumps(self) -> None:
        curve = lowered([(-1, 1.2), (2, 5), (6, 11)], depth=standards.MAX_DUCK_DB)
        steps = [abs(second - first) for first, second in pairwise(curve)]
        self.assertLess(max(steps), standards.MAX_DUCK_DB / (standards.DUCK_ATTACK_S * CURVE_RATE) + 0.05)

    def test_voice_without_pauses_keeps_the_music_low(self) -> None:
        self.assertEqual({round(value, 2) for value in lowered([])}, {12})

    def test_curve_covers_the_whole_film(self) -> None:
        self.assertGreater(len(lowered([], duration=3.5)), 3.5 * CURVE_RATE)


class PlanTests(DuckingCase):
    def test_both_files_get_a_known_loudness(self) -> None:
        self.ffmpeg(voice=-30, music=-8)
        mix = plan(VOICE, MUSIC, Path(), 12)
        self.assertTrue(mix.voice.filters.endswith(",volume=10.00dB"), mix.voice.filters)
        self.assertTrue(mix.music.filters.endswith(",volume=-14.00dB"), mix.music.filters)
        self.assertEqual(mix.voice.lufs - mix.music.lufs, standards.MUSIC_BELOW_VOICE_DB)

    def test_volume_sets_the_balance(self) -> None:
        self.ffmpeg()
        full, half = (plan(VOICE, Audio("music.wav", volume=volume), Path(), 12).music.lufs for volume in (1, 0.5))
        self.assertAlmostEqual(full - half, 6.02, places=2)

    def test_depth_has_a_default(self) -> None:
        self.ffmpeg()
        depths = [plan(VOICE, MUSIC, Path(), 12, depth).depth for depth in (None, 0, 20)]
        self.assertEqual(depths, [standards.DUCK_DB, 0, 20])

    def test_pause_is_measured_against_the_loudness_of_the_voice(self) -> None:
        fake = self.ffmpeg(silences=silence((4, 8)))
        self.assertEqual(plan(VOICE, MUSIC, Path(), 12).pauses, ((4, 8),))
        self.assertIn("silencedetect=noise=-34dB:duration=1", fake.filters("silencedetect")[0])

    def test_music_does_not_change_at_the_edges_of_the_film(self) -> None:
        for silences in (silence((0, 2), (9, None)), silence((-0.01, 2), (9, 11.99))):
            with self.subTest(silences):
                self.ffmpeg(silences=silences)
                curve = gain_curve(plan(VOICE, MUSIC, Path(), 12))
                self.assertEqual((curve[0], curve[1500]), (CURVE_FULL, CURVE_FULL))
                self.assertEqual((curve[10_000], curve[11_999]), (CURVE_FULL, CURVE_FULL))
                self.assertLess(curve[5000], CURVE_FULL / 3)

    def test_silent_part_is_refused(self) -> None:
        for name, levels in (("voice.wav", (-70, -8)), ("music.wav", (-20, -70))):
            self.ffmpeg(*levels)
            with self.subTest(name), self.assertRaisesRegex(ValueError, f"the chosen part of {name} is silent"):
                plan(VOICE, MUSIC, Path(), 12)


class FilmSoundTests(DuckingCase):
    def film(self, **sounds: Any) -> FilmSpec:
        return film_spec(duration_s=12, **sounds)

    def test_film_with_one_sound_or_none_is_made_as_before(self) -> None:
        self.ffmpeg()
        with film_sound(self.film(), Path()) as track:
            self.assertIsNone(track)
        for name, role in (("audio", "music"), ("voice", "voice"), ("music", "music")):
            sound: dict[str, Any] = {"file": "music.wav", "start_s": 2, "volume": 0.5}
            with self.subTest(name), film_sound(self.film(**{name: sound}), Path()) as track:
                self.assertEqual(track, replace(prepare(Audio(**sound), Path(), 12, -14), role=role))

    def test_mix_is_limited_levelled_and_deleted(self) -> None:
        fake = self.ffmpeg(silences=silence((4, 8)))
        film = self.film(voice={"file": "voice.wav"}, music={"file": "music.wav"}, duck_db=20)
        with film_sound(film, Path()) as track:
            assert track is not None
            self.assertTrue(track.file.parent.is_dir())
            self.assertRegex(track.filters, r"^alimiter=limit=-\d+\.\d\ddB:level=false:latency=1,loudnorm=I=-14:")
        self.assertFalse(track.file.parent.exists())
        self.assertAlmostEqual(20 * log10(fake.curve[1000] / fake.curve[6000]), -20, delta=0.01)

    def test_voice_and_lowered_music_get_the_gain_of_the_mix(self) -> None:
        fake = self.ffmpeg()
        with film_sound(self.film(voice={"file": "voice.wav"}, music={"file": "music.wav"}), Path()) as track:
            assert track is not None
            voice, music = track.sources
        self.assertEqual((voice.role, voice.file.name), ("voice", "voice.wav"))
        self.assertEqual((music.role, music.filters), ("music", "anull,volume=1.0000dB"))
        self.assertTrue(voice.filters.endswith("dB,volume=1.0000dB"), voice.filters)
        mixed = next(command for command in fake.commands if "amix" in " ".join(command))
        self.assertIn(str(music.file), mixed)
        self.assertIn("asplit[low][alone]", mixed[mixed.index("-filter_complex") + 1])

    def test_failed_mix_names_the_reason_and_leaves_no_file(self) -> None:
        fake = self.ffmpeg(mix_error="No space left on device")
        film = self.film(voice={"file": "voice.wav"}, music={"file": "music.wav"})
        with (
            self.assertRaisesRegex(RuntimeError, "cannot mix the voice with the music: No space"),
            film_sound(film, Path()),
        ):
            self.fail("a broken mix was used")
        self.assertFalse(Path(fake.commands[-1][-1]).parent.exists())


class VoiceOverMusicTests(DuckingCase):
    def test_films_without_both_sounds_have_no_difference(self) -> None:
        for sounds in ({}, {"voice": {"file": "voice.wav"}}, {"audio": {"file": "music.wav"}}):
            self.assertIsNone(voice_over_music(film_spec(**sounds), Path()))

    def test_difference_is_measured_only_while_the_voice_speaks(self) -> None:
        fake = self.ffmpeg(voice=-19, music=-23, silences=silence((4, 8)))
        film = film_spec(duration_s=12, voice={"file": "voice.wav"}, music={"file": "music.wav"}, duck_db=9)
        self.assertEqual(voice_over_music(film, Path()), -19 - -23 + 9)
        self.assertEqual(len(fake.filters("aselect='not(between(t,4,8))'")), 2)


class DuckingRuleTests(unittest.TestCase):
    def test_defaults_keep_the_voice_clear(self) -> None:
        self.assertEqual((standards.DUCK_DB, standards.MUSIC_BELOW_VOICE_DB), (12, 2))
        self.assertGreater(standards.DUCK_DB + standards.MUSIC_BELOW_VOICE_DB, standards.MIN_VOICE_OVER_MUSIC_DB)
        self.assertEqual(standards.MIN_VOICE_OVER_MUSIC_DB, 10)
        self.assertEqual(standards.MAX_DUCK_DB, 40)

    def test_shortest_pause_has_room_for_both_changes(self) -> None:
        self.assertEqual((standards.DUCK_ATTACK_S, standards.DUCK_RELEASE_S, standards.DUCK_MIN_PAUSE_S), (0.1, 0.5, 1))
        self.assertLess(standards.DUCK_ATTACK_S + standards.DUCK_RELEASE_S, standards.DUCK_MIN_PAUSE_S)


if __name__ == "__main__":
    unittest.main()
