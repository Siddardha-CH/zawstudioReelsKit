import importlib.util
import unittest
from typing import TYPE_CHECKING
from unittest import mock

from reelskit.sound.library import EFFECTS, SWELLING

HAS_PACKAGES = all(importlib.util.find_spec(name) is not None for name in ("numpy", "scipy"))

if TYPE_CHECKING or HAS_PACKAGES:
    import numpy as np

    from reelskit.sound.mix import loudness
    from reelskit.sound.recipes import EFFECT_LUFS, HIGHEST_PEAK, RECIPES, effect, loudest
    from reelskit.sound.synth import SR


@unittest.skipUnless(HAS_PACKAGES, "numpy and scipy are not installed")
class RecipeTests(unittest.TestCase):
    def test_every_effect_of_the_list_is_made_without_a_network_connection(self) -> None:
        self.assertEqual(list(RECIPES), list(EFFECTS))
        with mock.patch("socket.socket", side_effect=AssertionError("an effect opened a connection")):
            for name in EFFECTS:
                sound = effect(name)
                with self.subTest(name):
                    self.assertEqual((sound.ndim, sound.shape[1]), (2, 2))
                    self.assertTrue(0.05 < len(sound) / SR < 3.5, len(sound) / SR)
                    self.assertTrue(np.isfinite(sound).all())

    def test_the_same_name_and_seed_give_the_same_sound(self) -> None:
        first = {(name, seed): effect(name, seed).tobytes() for name in EFFECTS for seed in (1, 2)}
        self.assertEqual(len(set(first.values())), len(first))
        for name, seed in reversed(first):
            with self.subTest(name, seed=seed):
                self.assertEqual(effect(name, seed).tobytes(), first[name, seed])

    def test_no_effect_clicks_or_is_too_loud(self) -> None:
        for name in EFFECTS:
            sound = effect(name)
            peak = float(np.abs(sound).max())
            with self.subTest(name):
                self.assertEqual(float(np.abs(sound[[0, -1]]).max()), 0)
                self.assertLess(peak, HIGHEST_PEAK + 1e-9)
                if peak < HIGHEST_PEAK - 1e-6:
                    self.assertAlmostEqual(loudness(sound), EFFECT_LUFS, delta=0.05)

    def test_only_effects_that_swell_become_loud_after_their_start(self) -> None:
        for name in EFFECTS:
            for seed in (1, 2, 3):
                sound = effect(name, seed)
                power = np.convolve(np.sum(sound**2, axis=1), np.ones(SR // 50), "same")
                loud_after = float(np.argmax(power > power.max() / 10) / SR)
                with self.subTest(name, seed=seed):
                    self.assertEqual(loud_after > 0.06, name in SWELLING, loud_after)

    def test_loudest_is_the_middle_of_the_strongest_part(self) -> None:
        sound = np.full((SR, 2), 0.1)
        sound[int(0.6 * SR) : int(0.62 * SR)] = 0.8
        self.assertAlmostEqual(loudest(sound), 0.61, delta=0.001)

    def test_an_unknown_name_gets_all_the_names(self) -> None:
        with self.assertRaisesRegex(ValueError, "unknown effect 'woosh'.* whoosh"):
            effect("woosh")


if __name__ == "__main__":
    unittest.main()
