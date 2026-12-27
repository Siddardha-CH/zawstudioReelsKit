import re
import tempfile
import unittest
from pathlib import Path
from subprocess import CompletedProcess
from typing import Any
from unittest import mock

from reelskit import standards
from reelskit.film import tracks
from reelskit.film.ducking import VOICE_LUFS
from reelskit.film.soundtrack import Track
from reelskit.film.spec import FilmSpec
from reelskit.sound.loudness import TRUE_PEAK_DB, Loudness
from support import film_spec, scene

SCENES = [scene(start=0, end=3, name="hook"), scene(start=3.01, end=8, name="menu", text="B")]
MUSIC_LUFS = VOICE_LUFS - standards.MUSIC_BELOW_VOICE_DB


def track(name: str, role: str = "effect", **changes: Any) -> dict[str, Any]:
    return {"file": f"{name}.wav", "role": role} | changes


def film(*sounds: dict[str, Any], **changes: Any) -> FilmSpec:
    return film_spec(**{"duration_s": 8, "scenes": SCENES, "tracks": list(sounds)} | changes)


class FakeFfmpeg:
    """Answers like ffprobe and ffmpeg for files of 2 s, whose loudness and peak are given by name."""

    def __init__(self, levels: dict[str, tuple[float, float]]) -> None:
        self.levels = levels
        self.commands: list[list[str]] = []

    def __call__(self, command: list[str], **_: Any) -> CompletedProcess[str]:
        self.commands.append(command)
        if command[0] == "ffprobe":
            return CompletedProcess(command, 0, "index=0\nduration=2.0\n", "")
        name = Path(command[command.index("-i") + 1]).stem
        lufs, peak = self.levels.get(name, (-20, -10))
        return CompletedProcess(command, 0, "", f"    I:   {lufs:.1f} LUFS\n    Peak:   {peak:.1f} dBFS\n")

    def played(self, role: str) -> list[tuple[float, int]]:
        """Return the gain and the first sample of every sound in the sum of a role."""
        sums = [command for command in self.commands if "-filter_complex" in command]
        command = next(command for command in sums if Path(command[-1]).name == f"{role}.wav")
        graph = command[command.index("-filter_complex") + 1]
        found = re.findall(r"volume=(-?[\d.]+)dB,adelay=(\d+)S:all=1", graph)
        return [(float(gain), int(sample)) for gain, sample in found]


class TimeTests(unittest.TestCase):
    def test_every_sound_of_the_film_has_a_role_and_a_start(self) -> None:
        spec = film(track("bell", at=2), voice={"file": "voice.wav", "volume": 0.5}, music={"file": "song.wav"})
        found = [(sound.file, sound.role, sound.at, sound.volume) for sound in tracks.all_tracks(spec)]
        self.assertEqual(
            found, [("voice.wav", "voice", 0, 0.5), ("song.wav", "music", 0, 1), ("bell.wav", "effect", 2, 1)]
        )
        only = tracks.all_tracks(film(audio={"file": "song.wav", "start_s": 4}))
        self.assertEqual([(sound.role, sound.start_s) for sound in only], [("music", 4)])

    def test_sound_of_a_scene_starts_with_its_first_frame(self) -> None:
        for fps, first in ((25, 3.04), (30, 3 + 1 / 30), (60, 3 + 1 / 60)):
            for at in (-0.5, 0, 1.25):
                spec = film(track("bell", scene="menu", at=at), fps=fps)
                with self.subTest(fps=fps, at=at):
                    self.assertAlmostEqual(tracks.start_of(spec.tracks[0], spec), first + at)

    def test_sound_moves_with_its_scene(self) -> None:
        for start in (1, 2.5, 6):
            moved = [scene(start=0, end=start), scene(start=start, end=8, name="menu")]
            tied, free = film(track("bell", scene="menu", at=0.2), track("bell", at=4), scenes=moved).tracks
            spec = film(scenes=moved)
            with self.subTest(start=start):
                self.assertAlmostEqual(tracks.start_of(tied, spec), start + 0.2)
                self.assertEqual(tracks.start_of(free, spec), 4)

    def test_unknown_scene_is_refused(self) -> None:
        spec = film(track("bell", scene="none"))
        with self.assertRaisesRegex(ValueError, "no scene has the name 'none'"):
            tracks.start_of(spec.tracks[0], spec)


class MixCase(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def ffmpeg(self, **levels: tuple[float, float]) -> FakeFfmpeg:
        fake = FakeFfmpeg(levels)
        self.enterContext(mock.patch("subprocess.run", side_effect=fake))
        return fake

    def stems(self, spec: FilmSpec) -> dict[str, Path]:
        return tracks.save_stems(spec, Path(), self.folder)


class StemTests(MixCase):
    def test_every_role_is_saved_with_its_sounds_at_their_times(self) -> None:
        fake = self.ffmpeg()
        spec = film(
            track("voice", "voice", at=0.5),
            track("song", "music"),
            track("bell", at=1.2),
            track("boom", scene="menu", at=-0.01),
        )
        stems = self.stems(spec)
        names = {role: file.name for role, file in stems.items()}
        self.assertEqual(names, {"voice": "voice.wav", "music": "lowered.wav", "effect": "effect.wav"})
        starts = {role: [sample / 48_000 for _, sample in fake.played(role)] for role in names}
        self.assertEqual(starts["voice"] + starts["music"], [0.5, 0])
        self.assertAlmostEqual(starts["effect"][0], 1.2, places=4)
        self.assertAlmostEqual(starts["effect"][1], 3 + 1 / 30 - 0.01, places=4)
        self.assertEqual(self.stems(film(track("bell"))).keys(), {"effect"})

    def test_role_sets_the_level_and_volume_the_balance(self) -> None:
        for sounds, role, expected in (
            ([track("voice", "voice")], "voice", [VOICE_LUFS + 30]),
            ([track("song", "music")], "music", [VOICE_LUFS + 8]),
            ([track("voice", "voice"), track("song", "music")], "music", [MUSIC_LUFS + 8]),
            ([track("bell"), track("bell", at=1, volume=0.5)], "effect", [VOICE_LUFS + 20, VOICE_LUFS + 13.98]),
        ):
            fake = self.ffmpeg(voice=(-30, -12), song=(-8, -1), bell=(-20, -14))
            with self.subTest(role=role, sounds=len(sounds)):
                self.stems(film(*sounds))
                for (gain, _), value in zip(fake.played(role), expected, strict=True):
                    self.assertAlmostEqual(gain, value, places=2)

    def test_peak_of_a_short_effect_is_limited(self) -> None:
        fake = self.ffmpeg(click=(-41, -6))
        self.stems(film(track("click")))
        self.assertEqual(fake.played("effect"), [(VOICE_LUFS + standards.EFFECT_PEAK_OVER_VOICE_DB + 6, 0)])

    def test_file_that_plays_many_times_is_prepared_once(self) -> None:
        fake = self.ffmpeg()
        self.stems(film(*(track("click", at=at / 2) for at in range(10)), track("click", at=7, start_s=0.5)))
        self.assertEqual(len([command for command in fake.commands if "-af" in command]), 2)
        self.assertEqual(len([command for command in fake.commands if command[0] == "ffprobe"]), 4)
        self.assertEqual([sample for _, sample in fake.played("effect")], [*range(0, 240_000, 24_000), 336_000])

    def test_many_sounds_are_added_in_groups(self) -> None:
        fake = self.ffmpeg()
        self.stems(film(*(track("click", at=number / 100) for number in range(70))))
        sums = [command for command in fake.commands if "-filter_complex" in command]
        self.assertEqual([command.count("-i") for command in sums], [32, 32, 6, 3])
        self.assertEqual(Path(sums[-1][-1]).name, "effect.wav")

    def test_silent_file_and_broken_file_are_named(self) -> None:
        self.ffmpeg(click=(-70, -120))
        with self.assertRaisesRegex(ValueError, r"the chosen part of click\.wav is silent"):
            self.stems(film(track("click")))
        failed = CompletedProcess([], 1, "", "Invalid data")
        with (
            mock.patch.object(tracks, "chosen_part", return_value=(Path("click.wav"), [])),
            mock.patch.object(tracks, "remaining", return_value=1),
            mock.patch("subprocess.run", return_value=failed),
            self.assertRaisesRegex(RuntimeError, "ffmpeg failed: Invalid data"),
        ):
            self.stems(film(track("click")))


class FilmMixTests(MixCase):
    def mix(self, peak: float, *results: float) -> str:
        """Return the filters of a mix with this peak, whose loudness is measured with these results."""
        return self.mixed(film(track("bell")), [], peak, *results).filters

    def mixed(self, spec: FilmSpec, clips: list[Track], peak: float, *results: float) -> Track:
        self.ffmpeg()
        found = [Loudness(value, peak, 1, -40, 0) for value in (-20.0, *results)]
        levels = iter(found)
        with (
            mock.patch.object(tracks, "analyse", side_effect=lambda *_, **__: next(levels)),
            mock.patch("reelskit.film.soundtrack.analyse", side_effect=lambda *_, **__: next(levels)),
        ):
            return tracks.film_mix(spec, Path(), clips, self.folder)

    def test_mix_reaches_the_target_with_a_reserve_for_its_peaks(self) -> None:
        filters = self.mix(-10, -20, -14)
        self.assertTrue(filters.startswith("volume=6.00dB,"), filters)
        limit = float(re.findall(r"alimiter=limit=([\d.]+)", filters)[0])
        self.assertAlmostEqual(limit, 10 ** ((TRUE_PEAK_DB - 1) / 20), places=4)

    def test_mix_of_sharp_sounds_stays_quieter(self) -> None:
        highest = TRUE_PEAK_DB - 1 + standards.MAX_PEAK_CUT_DB - -3
        self.assertTrue(self.mix(-3, -40, -25).startswith(f"volume={highest:.2f}dB,"))

    def test_mix_keeps_the_sound_of_every_role_and_clip(self) -> None:
        spec = film(track("bell"), track("song", "music"))
        clip = Track(Path("clip.wav"), "adelay=480S:all=1", "clip")
        mix = self.mixed(spec, [clip], -10, -20, -14)
        self.assertEqual(
            [(source.role, source.file.name, source.filters) for source in mix.sources],
            [
                ("music", "music.wav", "anull,volume=6.0000dB"),
                ("effect", "effect.wav", "anull,volume=6.0000dB"),
                ("clip", "clip.wav", "adelay=480S:all=1,volume=6.0000dB"),
            ],
        )


class BalanceTests(MixCase):
    def test_voice_is_compared_with_the_music_under_it(self) -> None:
        self.assertIsNone(tracks.voice_over_music(film(track("bell")), Path()))
        self.assertIsNone(tracks.voice_over_music(film(track("bell"), music={"file": "song.wav"}), Path()))
        self.ffmpeg(voice=(-18, -5), music=(-24, -9))
        spec = film(track("voice", "voice"), track("song", "music"), duck_db=9)
        self.assertEqual(tracks.voice_over_music(spec, Path()), -18 - -24 + 9)

    def test_music_that_never_plays_under_the_voice_is_not_compared(self) -> None:
        self.ffmpeg(voice=(-18, -5), music=(-70, -120))
        spec = film(track("voice", "voice"), track("song", "music", at=5))
        self.assertIsNone(tracks.voice_over_music(spec, Path()))


class RuleTests(unittest.TestCase):
    def test_effect_can_be_sharper_than_a_voice_but_not_cover_it(self) -> None:
        self.assertEqual(standards.EFFECT_PEAK_OVER_VOICE_DB, 14)
        self.assertLess(VOICE_LUFS + standards.EFFECT_PEAK_OVER_VOICE_DB, TRUE_PEAK_DB)

    def test_peaks_lose_a_part_of_their_height_at_most(self) -> None:
        self.assertEqual(standards.MAX_PEAK_CUT_DB, 12)


if __name__ == "__main__":
    unittest.main()
