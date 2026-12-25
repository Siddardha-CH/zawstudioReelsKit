import tempfile
import unittest
from pathlib import Path

from reelskit.film.spec import FilmSpec
from reelskit.film.validation import font_notes, validate_film
from support import FONT, film_spec, scene, tiny_font, touch


class FilmValidationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        touch(self.root / FONT)

    def assert_reported(self, spec: FilmSpec, fragment: str) -> None:
        problems = validate_film(spec, self.root)
        self.assertTrue(any(fragment in problem for problem in problems), problems)

    def test_valid_spec_has_no_problems(self) -> None:
        self.assertEqual(validate_film(film_spec(), self.root), [])

    def test_unsupported_fps_is_reported(self) -> None:
        self.assert_reported(film_spec(fps=29), "fps must be one of: 24, 25, 30, 50, 60")

    def test_scene_past_the_end_is_reported(self) -> None:
        self.assert_reported(film_spec(duration_s=8), "ends after the film")

    def test_text_outside_the_safe_margin_is_reported(self) -> None:
        self.assert_reported(film_spec(scenes=[scene(text="X" * 60, size=120)]), "scene 1: left edge")

    def test_box_outside_the_frame_is_reported(self) -> None:
        box = {"x": 1000, "y": 0, "w": 200, "h": 10, "color": "#FFFFFF"}
        self.assert_reported(film_spec(scenes=[scene(boxes=[box])]), "leaves the frame")

    def test_missing_files_are_reported(self) -> None:
        self.assert_reported(film_spec(logo="brand/missing.png"), "missing logo file: brand/missing.png")
        self.assert_reported(film_spec(scenes=[scene(font="fonts/Nope.ttf")]), "missing font file: fonts/Nope.ttf")
        self.assert_reported(film_spec(audio={"file": "music/none.mp3"}), "missing audio file: music/none.mp3")

    def test_characters_without_a_glyph_are_reported_for_each_scene(self) -> None:
        touch(self.root / FONT, tiny_font("Zazolcgejn "))
        touch(self.root / "fonts/Polish.ttf", tiny_font("Zazolcgejnżółćęśąźń "))
        texts = ({"text": "Zazolc"}, {"text": "Zażółć\ngęślą"}, {"text": "jaźń", "font": "fonts/Polish.ttf"})
        spec = film_spec(scenes=[scene(**text) for text in texts])
        message = "ż (U+017C), ó (U+00F3), ł (U+0142), ć (U+0107), ę (U+0119), ś (U+015B), ą (U+0105)"
        self.assertEqual(
            validate_film(spec, self.root),
            [f"scene 2: characters missing in {FONT}, use another font or change the text: {message}"],
        )

    def test_font_that_cannot_be_read_is_only_a_note(self) -> None:
        spec = film_spec(scenes=[scene()])
        message = f"{FONT} is not a TrueType or OpenType font, so its characters were not checked"
        self.assertEqual(validate_film(spec, self.root), [])
        self.assertEqual(font_notes(spec, self.root), [message])
        self.assertEqual(font_notes(film_spec(font="fonts/Nope.ttf"), self.root), [])
        touch(self.root / FONT, tiny_font("A"))
        self.assertEqual(font_notes(spec, self.root), [])

    def test_fades_longer_than_the_film_are_reported(self) -> None:
        touch(self.root / "song.wav")
        self.assertEqual(validate_film(film_spec(audio={"file": "song.wav", "fade_out_s": 15}), self.root), [])
        self.assert_reported(
            film_spec(audio={"file": "song.wav", "fade_in_s": 6, "fade_out_s": 10}), "fades are longer"
        )


if __name__ == "__main__":
    unittest.main()
