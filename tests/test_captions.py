import contextlib
import io
import json
import tempfile
import time
import unittest
from pathlib import Path

from reelskit.cli.app import main
from reelskit.project import caption_formats
from reelskit.project.captions import (
    Caption,
    Word,
    decode,
    export,
    font_problems,
    load,
    parse_srt,
    reading_problems,
    save,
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

    def test_many_unfinished_tags_are_read_quickly(self) -> None:
        for start in ("<a", "{\\"):
            with self.subTest(start=start):
                began = time.process_time()
                captions, _ = parse_srt(f"1\n00:00:01,000 --> 00:00:02,000\n{start * 100_000}")
                self.assertEqual(captions[0].text, start * 100_000)
                self.assertLess(time.process_time() - began, 5)

    def test_empty_captions_and_files_are_reported(self) -> None:
        self.assert_problem("1\n00:00:01,000 --> 00:00:02,000\n<b></b>", "caption 1", "has no text")
        self.assert_problem("\n\n", "the file has no captions")


class ExportTests(unittest.TestCase):
    def test_rounding_carries_across_minutes_and_hours(self) -> None:
        text = export([Caption(59.9996, 3599.9996, "Hi")], webvtt=False)
        self.assertEqual(text, "1\n00:01:00,000 --> 01:00:00,000\nHi\n")

    def test_webvtt_escapes_markup_without_changing_the_words(self) -> None:
        items = [Caption(1, 2, "A & B --> <b>")]
        text = export(items, webvtt=True)
        self.assertIn("A &amp; B --&gt; &lt;b&gt;", text)
        self.assertEqual(caption_formats.parse(text, ".vtt"), (items, []))
        with self.assertRaisesRegex(ValueError, "use WebVTT"):
            export(items, webvtt=False)

    def test_webvtt_keeps_word_times(self) -> None:
        words = (Word("First", 0.5), Word("<b>", 0.5), Word("words", 1.25))
        items = [Caption(0.5, 2, "First <b>\nwords", words), Caption(2, 3, "Late", (Word("Late", 2.4),))]
        text = export(items, webvtt=True)
        self.assertIn("\nFirst &lt;b&gt;\n<00:00:01.250>words\n", text)
        self.assertIn("\n<00:00:02.400>Late\n", text)
        self.assertEqual(caption_formats.parse(text, ".vtt"), (items, []))

    def test_rounding_keeps_a_word_inside_its_caption(self) -> None:
        text = export([Caption(0, 1, "a b", (Word("a", 0), Word("b", 0.9998)))], webvtt=True)
        items, problems = caption_formats.parse(text, ".vtt")
        self.assertEqual((problems, timing_problems(items, 1)), ([], []))
        self.assertEqual(items[0].words[1], Word("b", 0.999))

    def test_rounding_does_not_move_an_end_after_the_film(self) -> None:
        length = 128 / 30
        for webvtt, suffix in ((False, ".srt"), (True, ".vtt")):
            with self.subTest(suffix=suffix):
                text = export([Caption(1, length, "Last")], webvtt=webvtt, duration=length)
                items, problems = caption_formats.parse(text, suffix)
                self.assertEqual((problems, timing_problems(items, length)), ([], []))
                self.assertEqual(items[0].end, 4.266)

    def test_unusable_cues_are_refused(self) -> None:
        for items, message in (
            ([], "no captions"),
            ([Caption(0, 0.0001, "Hi")], "too short"),
            ([Caption(0, 1, "First\n \nLast")], "empty line"),
        ):
            with self.subTest(items=items), self.assertRaisesRegex(ValueError, message):
                export(items, webvtt=True)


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

    def test_known_end_of_a_word_is_checked(self) -> None:
        for end, limits in (
            (None, None),
            (2, None),
            (1.4, "from 0:01.500 to 0:02.000, not at 0:01.400"),
            (2.1, "from 0:01.500 to 0:02.000, not at 0:02.100"),
        ):
            with self.subTest(end=end):
                caption = Caption(1, 2, "a b", (Word("a", 1, 1.7), Word("b", 1.5, end)))
                expected = [f"caption 1 (0:01.000 to 0:02.000): the word 'b' must end {limits}"] if limits else []
                self.assertEqual(timing_problems([caption], None), expected)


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

    def test_export_and_reimport_keep_caption_times_and_multiline_text(self) -> None:
        self.assertEqual(self.captions(SRT), 0)
        before = self.target.read_bytes()
        for extension, name, options in (("srt", "reel.pl.srt", ["--language", "pl"]), ("vtt", "reel.vtt", [])):
            with self.subTest(extension=extension):
                self.assertEqual(main(["captions", str(self.project), "--export", extension, *options]), 0)
                self.assertEqual(self.target.read_bytes(), before)
                exported = self.project / "out" / name
                text = exported.read_text(encoding="utf-8")
                self.assertIn("Zażółć gęślą\n\n", text)
                self.assertIn("jaźń\ndruga linia\n", text)
                if extension == "srt":
                    self.assertTrue(text.startswith("1\n00:00:00,500 --> 00:00:02,000\n"))
                    self.assertIn("\n\n2\n00:00:02,000 --> 00:00:04,250\n", text)
                else:
                    self.assertTrue(text.startswith("WEBVTT\n\n00:00:00.500 --> 00:00:02.000\n"))
                self.target.unlink()
                self.assertEqual(main(["captions", str(self.project), str(exported)]), 0)
                self.assertEqual(self.target.read_bytes(), before)

    def test_export_creates_the_folder_and_only_replaces_other_text_on_request(self) -> None:
        self.captions(SRT)
        folder = self.project / "out"
        folder.rmdir()
        with contextlib.chdir(self.project):
            command = ["captions", ".", "--export", "srt", "--language", "en-GB"]
            output = Path("out/reel.en-GB.srt")
            self.assertEqual(main(command), 0)
            self.assertEqual(main(command), 0)
            saved = output.read_bytes()
            output.write_bytes(b"edited")
            self.assertEqual(main(command), 2)
            self.assertEqual(output.read_bytes(), b"edited")
            self.assertEqual(main([*command, "--replace"]), 0)
            self.assertEqual(output.read_bytes(), saved)

    def test_export_refuses_invalid_options_and_bad_timing_before_writing(self) -> None:
        self.captions(SRT)
        command = ["captions", str(self.project)]
        self.assertEqual(main([*command, "text.srt", "--export", "srt"]), 2)
        self.assertEqual(main([*command, "--language", "pl"]), 2)
        self.assertEqual(main([*command, "--from-audio", "voice.wav", "--export", "srt"]), 2)
        with self.assertRaises(SystemExit):
            main([*command, "--export", "vtt", "--language", "../../outside"])
        saved = self.target.read_bytes()
        self.assertEqual(main([*command, "--export", "srt", "--shift", "0.5"]), 2)
        self.assertIn("change the captions first", self.errors.getvalue())
        self.assertEqual(self.target.read_bytes(), saved)
        self.assertIn("language code", self.errors.getvalue())
        self.target.write_text('{"captions": [{"start": 0, "end": 31, "text": "Hi"}]}', encoding="utf-8")
        self.assertEqual(main([*command, "--export", "srt"]), 1)
        self.assertIn("ends after the film", self.errors.getvalue())
        self.assertEqual(list((self.project / "out").iterdir()), [])

    def test_srt_export_tells_that_word_times_are_lost(self) -> None:
        words = [{"text": "Hi", "start": 1.5}]
        item = {"start": 1, "end": 2, "text": "Hi", "words": words}
        self.target.write_text(json.dumps({"captions": [item]}), encoding="utf-8")
        for kind, told in (("vtt", False), ("srt", True)):
            with self.subTest(kind=kind):
                output = io.StringIO()
                with contextlib.redirect_stdout(output):
                    self.assertEqual(main(["captions", str(self.project), "--export", kind]), 0)
                self.assertEqual("SRT cannot hold word times" in output.getvalue(), told)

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
        backup = self.target.with_name("captions.backup-1.json")
        self.assertEqual(backup.read_bytes(), before)
        self.assertIn(f"copy of the old captions saved: {backup}", self.output.getvalue())

    def test_the_same_captions_need_no_copy(self) -> None:
        for _ in range(2):
            self.assertEqual(self.captions(SRT, "--replace"), 0)
        self.assertEqual(list(self.target.parent.glob("captions.backup*")), [])

    def test_saved_file_has_only_the_word_times_that_are_known(self) -> None:
        with_ends = [Caption(0, 2, "a b", (Word("a", 0, 0.5), Word("b", 1, 2)))]
        without = [Caption(0, 2, "a b", (Word("a", 0), Word("b", 1))), Caption(2, 3, "c")]
        for items, words in (
            (with_ends, [{"text": "a", "start": 0, "end": 0.5}, {"text": "b", "start": 1, "end": 2}]),
            (without, [{"text": "a", "start": 0}, {"text": "b", "start": 1}]),
        ):
            with self.subTest(words=words):
                save(self.target, items)
                self.assertEqual(load(self.target), items)
                content = json.loads(self.target.read_text(encoding="utf-8"))["captions"]
                self.assertEqual(content[0]["words"], words)
        self.assertEqual(content[1], {"start": 2, "end": 3, "text": "c"})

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
