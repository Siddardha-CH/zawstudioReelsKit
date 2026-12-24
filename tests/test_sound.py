import importlib.util
import tempfile
import unittest
import wave
from collections.abc import Callable
from pathlib import Path
from typing import Any

HAS_SOUND = all(importlib.util.find_spec(name) for name in ("numpy", "scipy"))

if HAS_SOUND:
    import numpy as np

    from reelskit.sound import mix, synth


@unittest.skipUnless(HAS_SOUND, "numpy and scipy are not installed")
class SoundTests(unittest.TestCase):
    def test_loudness_of_a_reference_sine(self) -> None:
        sine = synth.stereo(np.sin(2 * np.pi * 997 * synth.timebase(3)))
        sine *= 10 ** (-20 / 20) / np.abs(sine).max()
        self.assertAlmostEqual(mix.loudness(sine), -20, delta=0.2)

    def test_limiter_respects_the_ceiling(self) -> None:
        loud = synth.stereo(synth.kick(0.5, 3) * 4)
        self.assertLessEqual(np.abs(mix.limit(loud, -2)).max(), 10 ** (-2 / 20) * 1.01)

    def test_master_reaches_the_target(self) -> None:
        rng = np.random.default_rng(1)
        bus = mix.Bus(3)
        for beat in range(6):
            bus.add(synth.kick(), beat * 0.5)
            bus.add(synth.supersaw([53, 60, 65], 0.4, rng), beat * 0.5, 0.4)
        mastered = mix.master(bus.data)
        self.assertTrue(np.isfinite(mastered).all())
        self.assertAlmostEqual(mix.loudness(mastered), -14, delta=0.5)

    def test_no_step_of_the_mix_returns_nan(self) -> None:
        rng = np.random.default_rng(1)
        steps: dict[str, Callable[[Any], Any]] = {
            "reverb": lambda x: mix.reverb(x, rng, 0.2),
            "short reverb": lambda x: mix.reverb(x, rng, 1 / synth.SR),
            "no reverb": lambda x: mix.reverb(x, rng, 0),
            "delay": lambda x: mix.delay(x, 0.01),
            "widen": lambda x: mix.widen(x, 1.5),
            "limit": mix.limit,
            "master": mix.master,
        }
        sounds = {
            "silence": np.zeros((synth.SR, 2)),
            "empty": np.zeros((0, 2)),
            "one sample": np.ones((1, 2)),
            "short": synth.stereo(synth.noise(0.05, rng)),
            "quiet": synth.stereo(synth.noise(0.6, rng)) * 1e-9,
            "constant": np.ones((synth.SR, 2)),
        }
        for step, apply in steps.items():
            for name, sound in sounds.items():
                with self.subTest(step=step, sound=name):
                    result = apply(sound)
                    self.assertEqual(result.shape, sound.shape)
                    self.assertTrue(np.isfinite(result).all())

    def test_silence_stays_silent(self) -> None:
        self.assertFalse(mix.master(np.zeros((synth.SR, 2))).any())

    def test_loudness_of_silence_and_short_sound(self) -> None:
        for size in (0, 100, synth.SR):
            self.assertEqual(mix.loudness(np.zeros((size, 2))), -np.inf)
        tone = synth.stereo(np.sin(2 * np.pi * 997 * synth.timebase(3)))
        self.assertAlmostEqual(mix.loudness(tone[: synth.SR // 5]), mix.loudness(tone), delta=0.5)

    def test_very_short_sound_reaches_the_target(self) -> None:
        mastered = mix.master(synth.stereo(synth.noise(0.2, np.random.default_rng(1))))
        self.assertAlmostEqual(mix.loudness(mastered), -14, delta=0.5)

    def test_mono_sound_goes_to_both_channels(self) -> None:
        tone = np.sin(2 * np.pi * 440 * synth.timebase(1)) * 0.5
        for name, sound in {"one dimension": tone, "one column": tone[:, np.newaxis]}.items():
            with self.subTest(sound=name):
                np.testing.assert_array_equal(mix.as_stereo(sound), np.stack([tone, tone], axis=1))
                self.assertAlmostEqual(mix.loudness(sound), mix.loudness(synth.stereo(tone)))
                self.assertEqual(mix.master(sound).shape, (synth.SR, 2))
        stereo = synth.stereo(tone, 0.5)
        self.assertIs(mix.as_stereo(stereo), stereo)

    def test_one_second_of_mono_is_written_as_one_second(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = mix.write_wav(Path(folder) / "mono.wav", np.zeros(synth.SR))
            with wave.open(str(path), "rb") as handle:
                self.assertEqual((handle.getnchannels(), handle.getnframes()), (2, synth.SR))

    def test_unusable_sound_is_refused_with_a_reason(self) -> None:
        cases: dict[str, tuple[Any, str]] = {
            "three channels": (np.zeros((10, 3)), r"\(samples,\), \(samples, 1\) or \(samples, 2\), not \(10, 3\)"),
            "three dimensions": (np.zeros((10, 2, 1)), r"not \(10, 2, 1\)"),
            "a number": (np.float64(0.5), r"not \(\)"),
            "not a number": (np.array([0.0, np.nan]), "NaN or infinite"),
            "infinity": (np.full((4, 2), np.inf), "NaN or infinite"),
        }
        with tempfile.TemporaryDirectory() as folder:
            steps: dict[str, Callable[[Any], Any]] = {
                "write_wav": lambda x: mix.write_wav(Path(folder) / "out.wav", x),
                "master": mix.master,
                "loudness": mix.loudness,
            }
            for name, (sound, message) in cases.items():
                for step, apply in steps.items():
                    with self.subTest(sound=name, step=step), self.assertRaisesRegex(ValueError, message):
                        apply(sound)
            with self.assertRaisesRegex(ValueError, "sound is empty"):
                mix.write_wav(Path(folder) / "out.wav", np.zeros(0))

    def test_delay_shorter_than_one_sample_is_refused(self) -> None:
        sound = np.zeros((synth.SR, 2))
        for seconds in (0.0, -0.1, 0.5 / synth.SR, float("nan")):
            with self.subTest(seconds=seconds), self.assertRaisesRegex(ValueError, "at least one sample"):
                mix.delay(sound, seconds)
        self.assertEqual(mix.delay(sound, 2 / synth.SR).shape, sound.shape)

    def test_hit_before_zero_lowers_the_start(self) -> None:
        depth, release = 0.8, 0.24
        gain = mix.sidechain(synth.SR, [-0.05], depth, release)[:, 0]
        expected = 1 - depth * (1 - (int(0.05 * synth.SR) / synth.SR / release) ** 1.5)
        self.assertAlmostEqual(gain[0], expected, places=9)
        self.assertLess(gain[0], 1)
        self.assertEqual(gain[int(0.2 * synth.SR)], 1)
        self.assertTrue((mix.sidechain(synth.SR, [-1.0])[:, 0] == 1).all())
        self.assertAlmostEqual(mix.sidechain(synth.SR, [0.0], depth, release)[0, 0], 1 - depth)

    def test_bus_drops_sound_outside_the_track(self) -> None:
        bus = mix.Bus(0.1)
        bus.add(np.ones(synth.SR), -0.5)
        bus.add(np.ones(100), 5)
        self.assertEqual(len(bus.data), int(0.1 * synth.SR))


if __name__ == "__main__":
    unittest.main()
