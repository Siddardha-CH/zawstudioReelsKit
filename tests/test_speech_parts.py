import unittest
from array import array

from reelskit.sound.speech_parts import Part, recorded_words, without_pauses
from reelskit.sound.words import SpokenWord

RATE = 1000


def tone(seconds: float, level: float) -> bytes:
    """Return a tone that swings between two values."""
    return array("f", [level, -level] * round(seconds * RATE / 2)).tobytes()


class PartTests(unittest.TestCase):
    def parts(self, *sounds: tuple[float, float]) -> list[Part]:
        self.sound, parts = without_pauses(b"".join(tone(*sound) for sound in sounds), RATE)
        return [Part(*(round(value, 3) for value in (part.start, part.end, part.place))) for part in parts]

    def test_pause_becomes_a_short_gap(self) -> None:
        self.assertEqual(self.parts((1, 0.5), (2, 0), (1, 0.5)), [Part(0, 1.06, 0), Part(2.94, 4, 1.26)])
        self.assertEqual(len(self.sound) // 4, 2320)
        self.assertEqual(self.sound, tone(1, 0.5) + tone(0.32, 0) + tone(1, 0.5))

    def test_level_of_the_recording_does_not_matter(self) -> None:
        quiet, loud = (
            self.parts((1, 0.01 * level), (1, 0), (1, level), (1, 0.1 * level), (1, level)) for level in (0.01, 1)
        )
        self.assertEqual(quiet, loud)
        self.assertEqual([(part.start, part.end) for part in loud], [(1.94, 3.06), (3.94, 5)])

    def test_short_pause_and_loud_noise_stay(self) -> None:
        for middle in ((0.48, 0), (2, 0.2)):
            with self.subTest(middle=middle):
                self.assertEqual(len(self.parts((1, 0.5), middle, (1, 0.5))), 1)
        self.assertEqual(len(self.parts((1, 0.5), (0.5, 0), (1, 0.5))), 2)

    def test_silence_has_no_parts(self) -> None:
        self.assertEqual((self.parts((1, 0)), self.sound), ([], b""))
        self.assertEqual(self.parts(), [])


class WordTests(unittest.TestCase):
    def test_words_return_to_their_part_of_the_recording(self) -> None:
        parts = [Part(1, 2, 0), Part(5, 6, 1.2)]
        for spoken, recorded in (
            ((0, 0.5), (1, 1.5)),
            ((0.8, 1.25), (1.8, 2)),
            ((1.15, 1.6), (5, 5.4)),
            ((1.05, 1.1), (2, 2)),
            ((2, 9), (5.8, 6)),
        ):
            with self.subTest(spoken=spoken):
                (word,) = recorded_words([SpokenWord("Hi", *spoken)], parts)
                self.assertEqual((round(word.start, 3), round(word.end, 3)), recorded)


if __name__ == "__main__":
    unittest.main()
