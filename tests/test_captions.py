import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from reelskit.cli.app import main
from reelskit.project.captions import (
    Caption,
    Word,
    decode,
    font_problems,
    parse_srt,
    reading_problems,
    text_problems,
    timing_problems,
)
from reelskit.project.config import check_project, warnings
from support import scene, tiny_font, touch

SRT = """1
00:00:00,500 --> 00:00:02,000
<i>Zażółć</i> gęślą

2
00:00:02,000 --> 00:00:04,250 X1:10 X2:20
{\\an8}jaźń
druga linia
"""
CAPTIONS = [Caption(0.5, 2, "Zażółć gęślą"), Caption(2, 4.25, "jaźń\ndruga linia")]


class DecodingTests(unittest.TestCase):
    def test_polish_letters_survive_every_common_encoding(self) -> None:
        for encoding, name in (
            ("utf-8", "UTF-8"),
            ("utf-8-sig", "UTF-8"),
            ("utf-16", "UTF-16"),
            ("cp1250", "Windows-1250"),
        ):
            with self.subTest(encoding=encoding):
                text, found = decode(SRT.replace("\n", "\r\n").encode(encoding))
                self.assertEqual((parse_srt(text), found), ((CAPTIONS, []), name))


class ParsingTests(unittest.TestCase):
    def assert_problem(self, text: str, *parts: str) -> None:
        problems = parse_srt(text)[1]
        self.assertEqual(len(problems), 1, problems)
        for part in parts:
            self.assertIn(part, problems[0])

    def test_numbers_dots_and_short_fractions_are_optional_details(self) -> None:
        captions, problems = parse_srt("0:00:01.5 --> 0:00:02.25\nHi\n\n\n\n00:00:03,000 --> 00:00:04,000\n2026\n")
        self.assertEqual((captions, problems), ([Caption(1.5, 2.25, "Hi"), Caption(3, 4, "2026")], []))

    def test_times_without_hours_are_read(self) -> None:
        captions, problems = parse_srt("1\n00:01,500 --> 00:02,250\nHi\n\n2\n59:59,000 --> 1:00:01,000\nall")
        self.assertEqual((captions, problems), ([Caption(1.5, 2.25, "Hi"), Caption(3599, 3601, "all")], []))

    def test_text_without_a_time_is_named_by_its_place(self) -> None:
        self.assert_problem(SRT + "\nlost words\n", "caption 3, after 0:04.250", "text without a time: 'lost words'")

    def test_unreadable_time_is_reported(self) -> None:
        self.assert_problem("1\n00:00:01 --> 00:00:02,000\nHi", "caption 1, at the start of the file", "cannot read")

    def test_missing_empty_line_is_reported(self) -> None:
        text = "1\n00:00:01,000 --> 00:00:02,000\nA\n2\n00:00:02,000 --> 00:00:03,000\nB"
        self.assert_problem(text, "caption 1 (0:01.000 to 0:02.000)", "an empty line is missing")

    def test_empty_captions_and_files_are_reported(self) -> None:
        self.assert_problem("1\n00:00:01,000 --> 00:00:02,000\n<b></b>", "caption 1", "has no text")
        self.assert_problem("\n\n", "the file has no captions")


class TimingTests(unittest.TestCase):
    def test_correct_times_pass(self) -> None:
        self.assertEqual(timing_problems(CAPTIONS, 4.25), [])
        self.assertEqual(timing_problems(CAPTIONS, None), [])

    def test_every_mistake_names_the_caption_and_its_time(self) -> None:
        captions = [Caption(0, 2, "a"), Caption(1.5, 3, "b"), Caption(4, 4, "c"), Caption(5, 61, "d")]
        self.assertEqual(
            timing_problems(captions, 60),
            [
                "caption 3 (0:04.000 to 0:04.000): ends before it starts",
                "caption 4 (0:05.000 to 1:01.000): ends after the film, which lasts 1:00.000",
                "caption 2 (0:01.500 to 0:03.000): overlaps caption 1, 0:02.000 is its end",
            ],
        )

    def test_caption_before_the_film_is_reported(self) -> None:
        self.assertEqual(
            timing_problems([Caption(-5, 2, "a")], 60), ["caption 1 (-0:05.000 to 0:02.000): starts before the film"]
        )

    def test_words_start_in_their_order_during_the_caption(self) -> None:
        for starts, limits in (
            ((1, 1, 1.9), None),
            ((0.9, 1, 1.5), "'a' must start from 0:01.000 and before 0:02.000, not at 0:00.900"),
            ((1, 1.5, 1.4), "'c' must start from 0:01.500 and before 0:02.000, not at 0:01.400"),
            ((1, 2, 3), "'b' must start from 0:01.000 and before 0:02.000, not at 0:02.000"),
        ):
            with self.subTest(starts=starts):
                words = tuple(Word(text, start) for text, start in zip("abc", starts, strict=True))
                expected = [f"caption 1 (0:01.000 to 0:02.000): the word {limits}"] if limits else []
                self.assertEqual(timing_problems([Caption(1, 2, "a b c", words)], None), expected)


class TextTests(unittest.TestCase):
    def test_caption_without_text_is_reported(self) -> None:
        self.assertEqual(text_problems(CAPTIONS), [])
        self.assertEqual(
            text_problems([Caption(0, 1, "a"), Caption(1, 2, " \n")]), ["caption 2 (0:01.000 to 0:02.000): has no text"]
        )

    def test_words_must_make_up_the_text(self) -> None:
        for texts, fits in (
            (("one", "two", "three"), True),
            (("one two", "th", "ree"), True),
            (("one", "two"), False),
            (("two", "one", "three"), False),
            (("one", "", "two", "three"), False),
            (("one", "two", "three", "four"), False),
        ):
            with self.subTest(texts=texts):
                caption = Caption(0, 1, " one two\nthree ", tuple(Word(text, 0) for text in texts))
                problem = "caption 1 (0:00.000 to 0:01.000): words must hold every word of the text in the same order"
                self.assertEqual(text_problems([caption]), [] if fits else [problem])


class ReadingTests(unittest.TestCase):
    def test_long_text_in_a_short_time_is_reported(self) -> None:
        text = "a long sentence that nobody can read"
        self.assertEqual(reading_problems([Caption(0, 2, text)]), [])
        self.assertEqual(
            reading_problems([Caption(0, 1, text)]),
            ["caption 1 (0:00.000 to 0:01.000): 36 characters in 1.0 s, readers need 1.8 s"],
        )

    def test_polish_text_needs_more_time(self) -> None:
        self.assertEqual(reading_problems([Caption(0, 1, "a" * 19)]), [])
        self.assertEqual(len(reading_problems([Caption(0, 1, "ż" * 19)])), 1)

    def test_single_words_are_read_as_one_sentence(self) -> None:
        words = [Caption(0, 0.1, "Every"), Caption(0.1, 0.8, "little"), Caption(0.8, 1.6, "word")]
        self.assertEqual(reading_problems(words), [])
        fast = [Caption(index / 10, (index + 1) / 10, "word") for index in range(5)]
        self.assertIn("captions 1 to 5 (from 0:00.000)", reading_problems(fast)[0])


class FontTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        touch(self.root / "Latin.ttf", tiny_font("Zazolcgesldrugini "))
        touch(self.root / "Polish.ttf", tiny_font("żółćęśą"))
        touch(self.root / "Web.ttf", b"wOF2")

    def test_missing_characters_are_listed_once_with_the_first_caption(self) -> None:
        self.assertEqual(
            font_problems([Caption(0, 1, "druga linia"), *CAPTIONS], self.root, ["Latin.ttf"]),
            [
                "characters missing in Latin.ttf, first in caption 2 (0:00.500 to 0:02.000), "
                "use another font or change the text: ż (U+017C), ó (U+00F3), ł (U+0142), ć (U+0107), ę (U+0119), "
                "ś (U+015B), ą (U+0105), j (U+006A), ź (U+017A), ń (U+0144)"
            ],
        )

    def test_character_is_missing_only_when_no_font_has_it(self) -> None:
        files = ["Latin.ttf", "Polish.ttf"]
        self.assertEqual(font_problems(CAPTIONS[:1], self.root, files), [])
        problems = font_problems(CAPTIONS, self.root, files)
        self.assertIn("missing in Latin.ttf and Polish.ttf, first in caption 2 ", problems[0])
        self.assertTrue(problems[0].endswith("change the text: j (U+006A), ź (U+017A), ń (U+0144)"))

    def test_nothing_is_reported_without_a_readable_font(self) -> None:
        self.assertEqual(font_problems(CAPTIONS, self.root, []), [])
        self.assertEqual(font_problems([], self.root, ["Web.ttf"]), [])
        self.assertEqual(
            font_problems(CAPTIONS, self.root, ["Latin.ttf", "Web.ttf"]),
            ["Web.ttf is not a TrueType or OpenType font, so the characters of the captions were not checked"],
        )


class CommandTests(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(contextlib.chdir(self.enterContext(tempfile.TemporaryDirectory())))
        self.output = self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.errors = self.enterContext(contextlib.redirect_stderr(io.StringIO()))
        main(["init", "reel"])
        self.project = Path("work/projects/reel")
        self.target = self.project / "data" / "captions.json"
        for name, field in (("motion.json", "duration"), ("reel.json", "duration_s")):
            path = self.project / "data" / name
            path.write_text(json.dumps(json.loads(path.read_text(encoding="utf-8")) | {field: 30}), encoding="utf-8")

    def captions(self, text: str | None = None, *options: str) -> int:
        if text is None:
            return main(["captions", str(self.project)])
        Path("text.srt").write_text(text, encoding="utf-8")
        return main(["captions", str(self.project), "text.srt", *options])

    def test_import_is_saved_and_checked_again(self) -> None:
        self.assertEqual(self.captions(SRT), 0)
        self.assertIn("2 captions imported", self.output.getvalue())
        content = json.loads(self.target.read_text(encoding="utf-8"))
        self.assertEqual(content["captions"][0], {"start": 0.5, "end": 2, "text": "Zażółć gęślą"})
        self.assertEqual(self.captions(), 0)
        self.assertEqual(self.captions(SRT), 0)

    def test_captions_written_by_hand_are_checked_by_both_commands(self) -> None:
        wrong = [{"start": -5, "end": 1, "text": "A"}, {"start": 1, "end": 2, "text": ""}]
        self.target.write_text(json.dumps({"captions": wrong}), encoding="utf-8")
        for command in ("captions", "check"):
            with self.subTest(command):
                errors = self.enterContext(contextlib.redirect_stderr(io.StringIO()))
                self.assertEqual(main([command, str(self.project)]), 1)
                self.assertIn("caption 1 (-0:05.000 to 0:01.000): starts before the film", errors.getvalue())
                self.assertIn("caption 2 (0:01.000 to 0:02.000): has no text", errors.getvalue())

    def test_word_times_written_by_hand_are_checked(self) -> None:
        for words, problem in (
            ([{"text": "A", "start": 1}, {"text": "b", "start": 1.5}], None),
            ([{"text": "A", "start": 1}], "words must hold every word of the text in the same order"),
            ([{"text": "A", "start": 1}, {"text": "b", "start": 2}], "the word 'b' must start from 0:01.000"),
        ):
            with self.subTest(words=words):
                caption = {"start": 1, "end": 2, "text": "A b", "words": words}
                self.target.write_text(json.dumps({"captions": [caption]}), encoding="utf-8")
                self.assertEqual(self.captions(), 1 if problem else 0)
                self.assertIn(problem or "", self.errors.getvalue())

    def test_problems_stop_the_import(self) -> None:
        self.assertEqual(self.captions(SRT.replace("00:00:04,250", "00:00:44,250")), 1)
        self.assertIn("ends after the film, which lasts 0:30.000", self.errors.getvalue())
        self.assertFalse(self.target.exists())

    def test_other_captions_are_replaced_only_on_request(self) -> None:
        self.captions(SRT)
        before = self.target.read_bytes()
        self.assertEqual(self.captions(SRT.replace("druga", "inna")), 2)
        self.assertEqual(self.target.read_bytes(), before)
        self.assertEqual(self.captions(SRT.replace("druga", "inna"), "--replace"), 0)
        self.assertNotEqual(self.target.read_bytes(), before)

    def test_replace_repairs_a_damaged_file(self) -> None:
        self.target.write_text('{"captions": [', encoding="utf-8")
        self.assertEqual(self.captions(SRT), 2)
        self.assertIn("captions.json: invalid JSON", self.errors.getvalue())
        self.assertEqual(self.captions(SRT, "--replace"), 0)
        self.assertEqual(self.captions(), 0)

    def test_missing_captions_and_project_are_explained(self) -> None:
        self.assertEqual(self.captions(), 2)
        self.assertIn("import an SRT, WebVTT or ASS file first", self.errors.getvalue())
        self.assertEqual(main(["captions", "missing"]), 2)
        self.assertIn("no such project", self.errors.getvalue())

    def test_project_check_covers_the_captions(self) -> None:
        self.captions(SRT)
        content = {"captions": [{"start": 29, "end": 31, "text": "x" * 80}]}
        self.target.write_text(json.dumps(content), encoding="utf-8")
        self.assertIn("captions.json: caption 1 (0:29.000 to 0:31.000): ends after", check_project(self.project)[0])
        self.assertIn("captions.json: caption 1", warnings(self.project)[0])
        self.target.write_text('{"captions": [{"start": 1, "text": "x"}]}', encoding="utf-8")
        self.assertEqual(check_project(self.project), ["captions.json: captions item 1: missing fields: end"])

    def test_captions_are_checked_with_the_fonts_of_the_film(self) -> None:
        self.captions(SRT)
        touch(Path("Latin.ttf"), tiny_font("abcdefghijklmnopqrstuvwxyzZ "))
        touch(self.project / "film" / "index.html", b"<style>@font-face { src: url(/Latin.ttf) }</style>")
        text_film = {"duration_s": 15, "size": [1080, 1920], "background": "#000000", "font": "Latin.ttf"}
        page = (self.project / "film" / "index.html").as_posix()
        for name, film in (
            ("film.json", text_film | {"scenes": [scene(text="abc")]}),
            ("motion.json", {"page": page, "duration": 15}),
        ):
            with self.subTest(name=name):
                (self.project / "data" / name).write_text(json.dumps(film), encoding="utf-8")
                message = "characters missing in Latin.ttf, first in caption 1 (0:00.500 to 0:02.000)"
                self.assertEqual(check_project(self.project), [])
                self.assertIn(f"captions.json: {message}", "\n".join(warnings(self.project)))
                self.errors.seek(0)
                self.errors.truncate()
                self.assertEqual(self.captions(SRT), 0)
                self.assertIn(f"[WARN] {message}", self.errors.getvalue())
                (self.project / "data" / name).unlink()


if __name__ == "__main__":
    unittest.main()
