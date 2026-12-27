import math
import unittest
from itertools import pairwise
from pathlib import Path
from subprocess import CompletedProcess
from unittest import mock

from reelskit.film.soundtrack import MIX_ATTEMPTS, Track, _length, cut, mix, prepare, save_sound
from reelskit.film.spec import Audio
from reelskit.sound.loudness import Loudness


class CutTests(unittest.TestCase):
    def test_fades_follow_the_end_of_the_film(self) -> None:
        filters = cut(Audio("a.wav", start_s=5, fade_in_s=0.5, fade_out_s=2), 60, 10)
        self.assertEqual(filters[0], "atrim=start=5:duration=10")
        self.assertIn("afade=t=in:d=0.5", filters)
        self.assertIn("afade=t=out:st=8:d=2", filters)

    def test_short_track_fades_out_before_its_own_end(self) -> None:
        self.assertIn("afade=t=out:st=2:d=1", cut(Audio("a.wav", start_s=1, fade_out_s=1), 4, 10))

    def test_no_fades_by_default(self) -> None:
        self.assertNotIn("afade", ",".join(cut(Audio("a.wav"), 4, 10)))

    def test_start_after_the_end_of_the_track_is_refused(self) -> None:
        with self.assertRaisesRegex(ValueError, r"starts at 9 s, but song\.mp3 lasts 4\.0 s"):
            cut(Audio("music/song.mp3", start_s=9), 4, 10)


class LengthTests(unittest.TestCase):
    def length(self, *outputs: str) -> float:
        answers = [CompletedProcess([], 0, output, "") for output in outputs]
        with mock.patch("subprocess.run", side_effect=answers) as self.process:
            return _length(Path("voice.webm"))

    def test_stored_length_is_used(self) -> None:
        self.assertEqual(self.length("index=0\nduration=12.5\n"), 12.5)

    def test_missing_length_is_measured_from_the_packets(self) -> None:
        self.assertEqual(self.length("index=0\nduration=N/A\n", "0.000000\n9.980000\nN/A\n9.960000,\n"), 9.98)

    def test_missing_length_does_not_depend_on_the_first_time(self) -> None:
        for times, length in (("-0.007000\n9.994000\n", 10.001), ("99.993000\n109.994000\n", 10.001)):
            with self.subTest(times):
                self.assertAlmostEqual(self.length("index=0\nduration=N/A\n", times), length)

    def test_length_counts_from_the_start_of_the_file(self) -> None:
        self.assertAlmostEqual(self.length("index=1\nduration=N/A\n", "0.780000\n5.780000\n0.000000\n"), 5.78)
        self.assertIn("packet=pts_time:format=start_time", self.process.call_args.args[0])

    def test_sound_without_any_time_is_refused(self) -> None:
        with self.assertRaisesRegex(ValueError, r"cannot read the length of voice\.webm, save it as WAV or MP3"):
            self.length("index=0\nduration=N/A\n", "N/A\n")


class PrepareTests(unittest.TestCase):
    def prepare(self, integrated: float, volume: float = 1, file: str = "song.wav") -> str:
        return self.track(integrated, volume, file).filters

    def track(self, integrated: float, volume: float = 1, file: str = "song.wav") -> Track:
        measured = Loudness(integrated, -8, 14, -38, 0.1)
        with (
            mock.patch("reelskit.film.soundtrack.analyse", return_value=measured),
            mock.patch("reelskit.film.soundtrack._length", return_value=30),
        ):
            return prepare(Audio(file, volume=volume), Path(), 10, -14)

    def test_measured_track_is_levelled_with_one_gain(self) -> None:
        filters = self.prepare(-28)
        self.assertIn("loudnorm=I=-14:TP=-1.5:LRA=14:linear=true:measured_I=-28:measured_TP=-8", filters)
        self.assertTrue(filters.endswith("apad=whole_dur=10"))

    def test_volume_is_applied_after_the_loudness(self) -> None:
        filters = self.prepare(-28, 0.5)
        self.assertGreater(filters.index("volume=0.5"), filters.index("loudnorm"))

    def test_only_the_sound_of_a_video_follows_its_time_stamps(self) -> None:
        self.assertTrue(
            self.prepare(-20, file="take 1.MOV").startswith("aresample=48000:async=1000:first_pts=0,atrim=")
        )
        self.assertTrue(self.prepare(-20).startswith("atrim="))

    def test_track_knows_its_whole_gain(self) -> None:
        self.assertEqual(self.track(-28).gain, 14)
        self.assertAlmostEqual(self.track(-28, 0.5).gain, 14 - 6.02, places=2)

    def test_silence_is_refused(self) -> None:
        with self.assertRaisesRegex(ValueError, r"the chosen part of song\.wav is silent"):
            self.prepare(-math.inf)


class MixTests(unittest.TestCase):
    def mix(self, *measured: float) -> tuple[str, list[str]]:
        answers = [Loudness(value, -3, 1, -30, 0) for value in measured]
        tracks = [Track(Path("song.wav"), "volume=0.2"), Track(Path("clip.wav"), "adelay=48000S:all=1")]
        with (
            mock.patch("reelskit.film.soundtrack.save_sound") as saved,
            mock.patch("reelskit.film.soundtrack.analyse", side_effect=answers) as self.analyse,
        ):
            track = mix(tracks, 10, -14, Path("mix.wav"))
        self.assertEqual(track.file, Path("mix.wav"))
        return track.filters, saved.call_args.args[0]

    def test_tracks_are_added_without_changing_their_balance(self) -> None:
        arguments = self.mix(-14)[1]
        files = [value for name, value in pairwise(arguments) if name == "-i"]
        self.assertEqual(files, ["song.wav", "clip.wav"])
        graph = (
            "[0:a:0]volume=0.2[t0];[1:a:0]adelay=48000S:all=1[t1];[t0][t1]amix=inputs=2:normalize=0,apad=whole_dur=10"
        )
        self.assertEqual(arguments[arguments.index("-filter_complex") + 1], graph)

    def test_gain_is_corrected_until_the_limited_sound_reaches_the_target(self) -> None:
        self.assertTrue(self.mix(-20, -15, -14.05)[0].startswith("volume=7.00dB,"))
        self.assertEqual(self.analyse.call_count, 3)
        self.assertIn("alimiter=limit=0.8414:level=0", self.mix(*[-20] * MIX_ATTEMPTS)[0])

    def test_mix_remembers_its_tracks_with_its_own_gain(self) -> None:
        voice = Track(Path("voice.wav"), "anull", "voice")
        music = Track(Path("music.wav"), "adelay=9S:all=1", "music")
        inner = Track(Path("inner.wav"), "loudnorm", gain=-2.5).made_of([voice, music])
        measured = [Loudness(value, -3, 1, -30, 0) for value in (-20, -14)]
        with (
            mock.patch("reelskit.film.soundtrack.save_sound"),
            mock.patch("reelskit.film.soundtrack.analyse", side_effect=measured),
        ):
            track = mix([inner, Track(Path("clip.wav"), "anull", "clip")], 10, -14, Path("mix.wav"))
        self.assertEqual(track.gain, 6)
        self.assertEqual(
            [(source.role, source.filters) for source in track.sources],
            [
                ("voice", "anull,volume=-2.5000dB,volume=6.0000dB"),
                ("music", "adelay=9S:all=1,volume=-2.5000dB,volume=6.0000dB"),
                ("clip", "anull,volume=6.0000dB"),
            ],
        )

    def test_inaudible_mix_is_left_as_it_is(self) -> None:
        self.assertTrue(self.mix(-math.inf)[0].startswith("volume=0.00dB,"))

    def test_failure_of_ffmpeg_is_shown(self) -> None:
        failed = mock.patch("subprocess.run", return_value=CompletedProcess([], 1, "", "no space left"))
        with failed, self.assertRaisesRegex(RuntimeError, "ffmpeg failed: no space left"):
            save_sound(["-i", "clip.mp4"], Path("clip.wav"))


if __name__ == "__main__":
    unittest.main()
