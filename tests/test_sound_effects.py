import importlib.util
import re
import unittest
import warnings
from typing import TYPE_CHECKING

from reelskit.sound import library
from reelskit.sound.cues import Cue
from support import ROOT

HAS_NUMPY = importlib.util.find_spec("numpy") is not None and importlib.util.find_spec("scipy") is not None

if HAS_NUMPY:
    import numpy as np

    from reelskit.sound.effects import EFFECT_LUFS, EFFECTS, play
    from reelskit.sound.mix import Bus, loudness
    from reelskit.standards import EFFECT_PEAK_OVER_VOICE_DB

if TYPE_CHECKING:
    from reelskit.sound.synth import Audio

RATE = 48_000


@unittest.skipUnless(HAS_NUMPY, "numpy and scipy are not installed")
class EffectTests(unittest.TestCase):
    def play(self, *cues: Cue, seconds: float = 4) -> Audio:
        bus = Bus(seconds)
        play(bus, cues)
        return bus.data

    def warnings_of(self, *names: str) -> list[str]:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            self.play(*(Cue(at, name) for at, name in enumerate(names, start=1)))
        return [str(warning.message) for warning in caught]

    def loudest(self, sound: Audio) -> float:
        """Return the middle of the loudest 50 ms."""
        window = np.ones(RATE // 20)
        return float(np.convolve((sound**2).sum(axis=1), window, "same").argmax()) / RATE

    def test_effects_of_the_library_are_heard_at_their_cue(self) -> None:
        for name in library.EFFECTS.keys() - EFFECTS.keys():
            sound = self.play(Cue(2, name))
            heard = float(np.abs(sound).max(axis=1).nonzero()[0][0]) / RATE
            with self.subTest(name):
                self.assertAlmostEqual(self.loudest(sound) if name in library.SWELLING else heard, 2, delta=0.06)

    def test_every_effect_is_heard_at_its_cue(self) -> None:
        for name in EFFECTS:
            with self.subTest(name):
                sound = self.play(Cue(2, name))
                self.assertAlmostEqual(self.loudest(sound), 2, delta=0.06)

    def test_docs_list_every_effect(self) -> None:
        docs = (ROOT / "docs/architecture/02-pipeline.md").read_text(encoding="utf-8")
        table = docs.partition("## Sound cues")[2].partition("## ")[0]
        self.assertEqual(re.findall(r"^\| `(\w+)` \|", table, re.MULTILINE), list(EFFECTS))

    def test_only_a_whoosh_and_a_riser_start_before_their_cue(self) -> None:
        early = {name for name in EFFECTS if np.abs(self.play(Cue(2, name))[: 2 * RATE]).max() > 0}
        self.assertEqual(early, {"whoosh", "riser"})
        self.assertEqual(np.abs(self.play(Cue(2, "riser"))[2 * RATE + 1 :]).max(), 0)

    def test_effects_are_equally_loud_unless_their_peak_is_too_high(self) -> None:
        highest_peak = 10 ** ((EFFECT_LUFS + EFFECT_PEAK_OVER_VOICE_DB) / 20)
        for name in EFFECTS:
            with self.subTest(name):
                sound = self.play(Cue(2, name))
                heard = np.flatnonzero(np.abs(sound).max(axis=1))
                sound = sound[heard[0] : max(heard[-1] + 1, heard[0] + 2 * RATE // 5)]
                peak = np.abs(sound).max()
                self.assertLessEqual(peak, highest_peak + 1e-6)
                if peak < highest_peak - 1e-6:
                    self.assertAlmostEqual(loudness(sound), EFFECT_LUFS, delta=2)

    def test_strength_sets_the_volume_and_the_same_name_gives_the_same_sound(self) -> None:
        strong, weak = self.play(Cue(1, "whoosh")), self.play(Cue(1, "whoosh", 0.5))
        self.assertTrue(np.array_equal(strong, self.play(Cue(1, "whoosh"))))
        self.assertTrue(np.allclose(weak * 2, strong))

    def test_cue_at_the_start_loses_only_the_part_before_the_film(self) -> None:
        self.assertGreater(np.abs(self.play(Cue(0.1, "whoosh"))[: RATE // 2]).max(), 0)

    def test_unknown_name_gives_one_warning_with_similar_names(self) -> None:
        self.assertEqual(
            self.warnings_of("woosh", "bell", "woosh"),
            ["no effect has the name 'woosh', so its cue at 1 s, 3 s is not heard, did you mean 'whoosh'?"],
        )
        self.assertEqual(
            self.warnings_of("Kick"),
            [
                "no effect has the name 'Kick', so its cue at 1 s is not heard, "
                "did you mean 'kick' or 'tick' or 'click'?"
            ],
        )
        self.assertEqual(
            self.warnings_of("trumpet"),
            [
                "no effect has the name 'trumpet', so its cue at 1 s is not heard, the names are: "
                "bell, boom, camera, clap, click, crash, error, glitch, hat, hit, kick, notification, paper, pluck, "
                "pop, rise, riser, sparkle, success, swipe, tick, typing, whoosh, zap"
            ],
        )

    def test_other_cues_are_heard_next_to_an_unknown_name(self) -> None:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            self.assertTrue(np.array_equal(self.play(Cue(1, "woosh"), Cue(2, "bell")), self.play(Cue(2, "bell"))))


if __name__ == "__main__":
    unittest.main()
