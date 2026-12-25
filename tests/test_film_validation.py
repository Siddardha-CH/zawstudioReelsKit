import struct
import tempfile
import unittest
from pathlib import Path

from reelskit.film.ffmpeg import LINE_SPACING
from reelskit.film.spec import CHAR_WIDTH_RATIO, FilmSpec
from reelskit.film.validation import font_notes, validate_film
from reelskit.standards import DEFAULT_FADE_S, LAYOUT_SIZE, MAX_TEXT_SIZE, MIN_TEXT_SIZE, SAFE_MARGIN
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

    def test_loudness_that_ffmpeg_cannot_make_is_reported(self) -> None:
        for lufs in (-70.0, -14.0, -5.0):
            with self.subTest(lufs):
                self.assertEqual(validate_film(film_spec(audio_lufs=lufs), self.root), [])
        for lufs in (-70.5, -4.9, 0.0, 14.0):
            with self.subTest(lufs):
                self.assert_reported(film_spec(audio_lufs=lufs), f"audio_lufs must be from -70 to -5, not {lufs:g}")

    def test_scene_past_the_end_is_reported(self) -> None:
        self.assert_reported(film_spec(duration_s=8), "ends after the film")

    def test_text_outside_the_safe_margin_is_reported(self) -> None:
        self.assert_reported(film_spec(scenes=[scene(text="X" * 60, size=120)]), "scene 1: left edge")

    def test_text_size_out_of_range_is_named(self) -> None:
        for size in (-20, 0, MIN_TEXT_SIZE - 1, MAX_TEXT_SIZE + 1, 5000):
            with self.subTest(size=size):
                self.assertEqual(
                    validate_film(film_spec(scenes=[scene(), scene(size=size)]), self.root),
                    [f"scene 2: size is {size}, it must be from 16 to 1464 px"],
                )
        for size in (MIN_TEXT_SIZE, MAX_TEXT_SIZE):
            with self.subTest(size=size):
                self.assertEqual(validate_film(film_spec(scenes=[scene(size=size, y=0)]), self.root), [])

    def test_largest_text_size_is_one_letter_between_the_margins(self) -> None:
        self.assertEqual(MAX_TEXT_SIZE, int((LAYOUT_SIZE[0] - 2 * SAFE_MARGIN) / CHAR_WIDTH_RATIO))

    def test_text_above_or_below_the_frame_is_reported(self) -> None:
        for text, lowest in (("A", 1800), ("A\nB\nC", 1560)):
            self.assertEqual(lowest, LAYOUT_SIZE[1] - round((text.count("\n") + 1) * 100 * LINE_SPACING))
            for y in (0, lowest):
                with self.subTest(text=text, y=y):
                    self.assertEqual(validate_film(film_spec(scenes=[scene(text=text, size=100, y=y)]), self.root), [])
            for y in (-400, -1, lowest + 1, 5000):
                with self.subTest(text=text, y=y):
                    self.assertEqual(
                        validate_film(film_spec(scenes=[scene(text=text, size=100, y=y)]), self.root),
                        [f"scene 1: y is {y}, it must be from 0 to {lowest} px to keep the whole text in the frame"],
                    )

    def test_text_higher_than_the_frame_is_reported(self) -> None:
        tall = scene(text="\n".join("A" * 20), size=100)
        self.assert_reported(film_spec(scenes=[tall]), "scene 1: the text is 2400 px high, more than the frame")

    def test_fade_must_fit_in_its_scene(self) -> None:
        short = scene(start=0.1, end=0.3)
        for fade in (0, 0.05, 0.2, DEFAULT_FADE_S):
            with self.subTest(fade=fade):
                self.assertEqual(validate_film(film_spec(scenes=[short | {"fade_s": fade}]), self.root), [])
        for fade in (-3, 0.21, 30):
            with self.subTest(fade=fade):
                self.assertEqual(
                    validate_film(film_spec(scenes=[short | {"fade_s": fade}]), self.root),
                    [f"scene 1: fade_s is {fade}, it must be from 0 to 0.2 s, the length of the scene"],
                )

    def test_scene_with_only_the_required_fields_passes(self) -> None:
        for end in (0.1, 2, 15):
            with self.subTest(end=end):
                self.assertEqual(validate_film(film_spec(scenes=[scene(end=end)]), self.root), [])

    def test_every_wrong_value_is_reported_at_once(self) -> None:
        problems = validate_film(film_spec(scenes=[scene(size=0, y=-400, fade_s=-3), scene(y=5000)]), self.root)
        self.assertEqual(
            [problem.split(" is ")[0] for problem in problems],
            ["scene 1: size", "scene 1: y", "scene 1: fade_s", "scene 2: y"],
        )

    def test_film_without_scenes_needs_a_composition(self) -> None:
        self.assertEqual(validate_film(film_spec(scenes=[]), self.root), ["scenes is empty, add at least one scene"])
        touch(self.root / "film/index.html")
        composed = FilmSpec.from_dict({"duration_s": 5, "composition": "film/index.html"})
        self.assertEqual(validate_film(composed, self.root), [])

    def test_box_outside_the_frame_is_reported(self) -> None:
        box = {"x": 1000, "y": 0, "w": 200, "h": 10, "color": "#FFFFFF"}
        self.assert_reported(film_spec(scenes=[scene(boxes=[box])]), "leaves the frame")

    def logo_problems(self, x: int, y: int, w: int) -> list[str]:
        logo = {"x": x, "y": y, "w": w}
        return validate_film(film_spec(logo="logo.png", scenes=[scene(), scene(logo=logo)]), self.root)

    def test_whole_box_of_a_logo_stays_in_the_frame(self) -> None:
        touch(self.root / "logo.png", b"\x89PNG\r\n\x1a\n" + struct.pack(">I4sII", 13, b"IHDR", 600, 401))
        for x, y, w in ((0, 0, 1080), (480, 1519, 600), (1079, 1919, 1), (0, 1719, 300)):
            with self.subTest(x=x, y=y, w=w):
                self.assertEqual(self.logo_problems(x, y, w), [])
        outside = ((-1, 0, 600, 401), (0, -1, 600, 401), (481, 0, 600, 401), (240, 1520, 600, 401), (0, 1720, 300, 201))
        for x, y, w, height in outside:
            with self.subTest(x=x, y=y, w=w):
                place = f"{w} x {height} px at x {x} and y {y}, the frame is 1080 x 1920 px"
                self.assertEqual(self.logo_problems(x, y, w), [f"the logo in scene 2 leaves the frame: {place}"])

    def test_logo_without_a_width_is_reported(self) -> None:
        touch(self.root / "logo.png")
        for w in (0, -5):
            with self.subTest(w=w):
                self.assertEqual(self.logo_problems(240, 300, w), [f"scene 2: logo w is {w}, it must be at least 1 px"])
        self.assertEqual(len(self.logo_problems(1080, 1920, 0)), 2)

    def test_logo_of_an_unknown_size_is_checked_without_its_height(self) -> None:
        touch(self.root / "logo.png", b"not a picture")
        self.assertEqual(self.logo_problems(240, 1919, 600), [])
        for x, y in ((481, 300), (240, 1920)):
            with self.subTest(x=x, y=y):
                place = f"600 px wide at x {x} and y {y}, the frame is 1080 x 1920 px"
                self.assertEqual(self.logo_problems(x, y, 600), [f"the logo in scene 2 leaves the frame: {place}"])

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
