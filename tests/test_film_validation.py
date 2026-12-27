import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from reelskit.film.layout import CHAR_WIDTH_RATIO
from reelskit.film.spec import FilmSpec
from reelskit.film.validation import font_notes, overlapping_texts, validate_film
from reelskit.standards import (
    DEFAULT_FADE_S,
    DEFAULT_LINE_HEIGHT,
    KERNING_RESERVE,
    LAYOUT_SIZE,
    MAX_DUCK_DB,
    MAX_TEXT_SIZE,
    MIN_TEXT_SIZE,
    SAFE_MARGIN,
)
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

    def test_each_of_the_texts_is_checked_on_its_own(self) -> None:
        good, wide = {"text": "Fits"}, {"text": "X" * 60, "size": 120, "place": "top"}
        texts = [good, wide, wide | {"align": "left"}, good | {"y": 1900}]
        self.assertEqual(
            validate_film(film_spec(scenes=[{"start": 0, "end": 2, "texts": texts[:1] * 3}]), self.root), []
        )
        self.assertEqual(
            validate_film(film_spec(scenes=[scene(), {"start": 0, "end": 2, "texts": texts}]), self.root),
            [
                "scene 2, text 4: y is 1900, it must be from 0 to 1805 px to keep the whole text in the frame",
                "scene 2, text 2: left edge at -1476 px, minimum is 130 px",
                "scene 2, text 2: right edge at 2556 px, maximum is 950 px",
                "scene 2, text 3: right edge at 4162 px, maximum is 950 px",
            ],
        )

    def test_clip_goes_with_no_text_and_with_several_texts(self) -> None:
        self.enterContext(mock.patch("shutil.which", return_value=None))
        clip, wide = {"file": touch(self.root / "clip.mp4").name}, {"text": "X" * 60, "size": 120}
        texts = [{"text": "Fits", "place": "top"}, wide]
        spec = film_spec(scenes=[{"start": 0, "end": 2, "clip": clip}, {"start": 0, "end": 2, "clip": clip}])
        self.assertEqual((validate_film(spec, self.root), overlapping_texts(spec, self.root)), ([], []))
        spec = film_spec(scenes=[{"start": 0, "end": 2, "clip": clip, "texts": texts}])
        self.assertEqual([problem[:15] for problem in validate_film(spec, self.root)], ["scene 1, text 2"] * 2)

    def test_width_is_measured_with_the_font_of_the_text(self) -> None:
        touch(self.root / FONT, tiny_font("iW", (500, 1000, 250)))
        touch(self.root / "fonts/Narrow.ttf", tiny_font("iW", (500, 100, 100)))
        for text, size in (("W" * 8, 100), ("i" * 32, 100), ("i\n\nWWWW", 200)):
            for align, crossed in (("left", 1), ("center", 2), ("right", 1)):
                with self.subTest(text=text, align=align):
                    fitting = scene(text=text, size=size, align=align, y=300)
                    self.assertEqual(validate_film(film_spec(scenes=[fitting]), self.root), [])
                    longer = fitting | {"text": f"{text}i"}
                    self.assertEqual(len(validate_film(film_spec(scenes=[longer]), self.root)), crossed)
                    narrow = longer | {"font": "fonts/Narrow.ttf"}
                    self.assertEqual(validate_film(film_spec(scenes=[narrow]), self.root), [])

    def test_measured_width_has_a_reserve_for_kerning(self) -> None:
        self.assertEqual(KERNING_RESERVE, 1.02)
        touch(self.root / FONT, tiny_font("W", (500, 1000)))
        self.assertEqual(
            validate_film(film_spec(scenes=[scene(text="WWWW", size=250, align="left")]), self.root),
            ["scene 1: right edge at 1150 px, maximum is 950 px"],
        )

    def test_width_of_an_unreadable_font_is_estimated(self) -> None:
        for content in (b"x", tiny_font("iW")):
            touch(self.root / FONT, content)
            for text in ("i" * 14, "W" * 14):
                with self.subTest(font=len(content), text=text):
                    self.assertEqual(validate_film(film_spec(scenes=[scene(text=text, size=100)]), self.root), [])
                    self.assert_reported(film_spec(scenes=[scene(text=text + "i", size=100)]), "left edge at 120 px")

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
            self.assertEqual(lowest, LAYOUT_SIZE[1] - round((text.count("\n") + 1) * 100 * DEFAULT_LINE_HEIGHT))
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
        late = {"start": 0.1, "end": 2, "texts": [{"text": "A", "start": 1.5, "fade_s": 0.6}]}
        self.assert_reported(film_spec(scenes=[late]), "scene 1, text 1: fade_s is 0.6, it must be from 0 to 0.5 s")
        for fade in (-3, 0.21, 30):
            with self.subTest(fade=fade):
                self.assertEqual(
                    validate_film(film_spec(scenes=[short | {"fade_s": fade}]), self.root),
                    [f"scene 1: fade_s is {fade}, it must be from 0 to 0.2 s, the time of the text"],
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
        both = film_spec(voice={"file": "music/me.wav"}, music={"file": "music/none.mp3"})
        self.assertEqual(
            validate_film(both, self.root),
            [
                "missing voice file: music/me.wav (put it in work/assets/music)",
                "missing music file: music/none.mp3 (put it in work/assets/music)",
            ],
        )

    def test_characters_without_a_glyph_are_reported_for_each_scene(self) -> None:
        touch(self.root / FONT, tiny_font("Zazolcgejn "))
        touch(self.root / "fonts/Polish.ttf", tiny_font("Zazolcgejnżółćęśąźń "))
        texts = ({"text": "Zazolc"}, {"text": "Zażółć\ngęślą"}, {"text": "jaźń", "font": "fonts/Polish.ttf"})
        spec = film_spec(scenes=[scene(**text) for text in texts])
        message = "ż (U+017C), ó (U+00F3), ł (U+0142), ć (U+0107), ę (U+0119), ś (U+015B), ą (U+0105)"
        problem = f"characters missing in {FONT}, use another font or change the text: {message}"
        self.assertEqual(validate_film(spec, self.root), [f"scene 2: {problem}"])
        together = film_spec(scenes=[{"start": 0, "end": 2, "texts": list(texts)}])
        self.assertEqual(validate_film(together, self.root), [f"scene 1, text 2: {problem}"])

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
        self.assert_reported(film_spec(music={"file": "song.wav", "fade_out_s": 16}), "music: the fades are longer")

    def test_audio_with_a_voice_or_music_is_refused(self) -> None:
        sound = {"file": touch(self.root / "song.wav").name}
        message = (
            "audio cannot be used together with voice or music: "
            "use voice and music for a voice with music, or only audio for one sound file"
        )
        for names, problems in (
            ("audio voice", [message]),
            ("audio music", [message]),
            ("audio voice music", [message]),
            ("audio", []),
            ("voice", []),
            ("music", []),
            ("voice music", []),
        ):
            with self.subTest(names=names):
                film = film_spec(**dict.fromkeys(names.split(), sound))
                self.assertEqual(validate_film(film, self.root), problems)

    def test_tracks_count_as_the_voice_and_the_music(self) -> None:
        self.enterContext(mock.patch("shutil.which", return_value=None))
        sound = {"file": touch(self.root / "song.wav").name}
        voice, music, effect = ([sound | {"role": role}] for role in ("voice", "music", "effect"))
        for film, problem in (
            ({"audio": sound, "tracks": effect}, None),
            ({"audio": sound, "tracks": voice}, "audio cannot be used together with voice or music"),
            ({"audio": sound, "tracks": music}, "audio cannot be used together with voice or music"),
            ({"voice": sound, "tracks": music, "duck_db": 12}, None),
            ({"tracks": voice + music + effect, "duck_db": 12}, None),
            ({"tracks": voice + effect, "duck_db": 12}, "it needs both voice and music"),
            ({"tracks": [*effect, sound | {"role": "effect", "scene": "x"}]}, "track 2: no scene has the name 'x'"),
        ):
            with self.subTest(film.keys(), problem=problem):
                if problem is None:
                    self.assertEqual(validate_film(film_spec(**film), self.root), [])
                else:
                    self.assert_reported(film_spec(**film), problem)

    def test_duck_db_needs_both_sounds_and_a_fitting_value(self) -> None:
        sound = {"file": touch(self.root / "song.wav").name}
        both = {"voice": sound, "music": sound}
        for value in (0, 12.5, MAX_DUCK_DB):
            self.assertEqual(validate_film(film_spec(**both, duck_db=value), self.root), [])
        for value in (-1, MAX_DUCK_DB + 1):
            self.assert_reported(film_spec(**both, duck_db=value), f"duck_db must be from 0 to 40, not {value:g}")
        for sounds in ({}, {"voice": sound}, {"music": sound}, {"audio": sound}):
            with self.subTest(sounds=sounds):
                self.assert_reported(film_spec(**sounds, duck_db=12), "it needs both voice and music")


if __name__ == "__main__":
    unittest.main()
