import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from reelskit.cli.app import main
from reelskit.project.caption_edit import Edit, Result, apply, changes, read, save, unknown_fields
from reelskit.schema import SpecError
from reelskit.standards import CAPTION_LINE_LENGTH, MAX_CAPTION_LINES

type Values = dict[str, Any]


def caption(start: float, end: float, text: str = "Hi", **others: Any) -> Values:
    return {"start": start, "end": end, "text": text} | others


def edited(items: list[Values], duration: float | None = 30, **changed: Any) -> Result:
    return apply({"captions": items}, Edit(**changed), duration)


def values(result: Result) -> list[Values]:
    return [part.values for part in result.parts]


def times(result: Result) -> list[tuple[float, float]]:
    return [(item["start"], item["end"]) for item in values(result)]


class MovingTests(unittest.TestCase):
    def test_every_caption_moves_without_a_first_moment(self) -> None:
        result = edited([caption(0.5, 1), caption(1, 2.25)], shift=0.4)
        self.assertEqual((times(result), result.problems), ([(0.9, 1.4), (1.4, 2.65)], []))

    def test_captions_before_zero_can_be_moved_back_into_the_film(self) -> None:
        self.assertEqual(times(edited([caption(-0.5, 1)], shift=0.5)), [(0, 1.5)])

    def test_only_times_from_the_moment_on_move(self) -> None:
        items = [caption(1, 4), caption(4, 5), caption(5.5, 7), caption(7, 8)]
        self.assertEqual(times(edited(items, shift=1, origin=5)), [(1, 4), (4, 5), (6.5, 8), (8, 9)])

    def test_a_caption_that_starts_at_the_moment_moves(self) -> None:
        self.assertEqual(times(edited([caption(1, 5), caption(5, 6)], shift=1, origin=5)), [(1, 5), (6, 7)])

    def test_a_caption_on_screen_at_the_moment_keeps_its_start(self) -> None:
        self.assertEqual(times(edited([caption(4, 6), caption(6, 7)], shift=0.5, origin=5)), [(4, 6.5), (6.5, 7.5)])

    def test_scaling_keeps_the_moment_in_place(self) -> None:
        items = [caption(1, 2), caption(10, 12), caption(12, 15)]
        self.assertEqual(times(edited(items, scale=0.9)), [(0.9, 1.8), (9, 10.8), (10.8, 13.5)])
        self.assertEqual(times(edited(items, scale=0.9, origin=10)), [(1, 2), (10, 11.8), (11.8, 14.5)])

    def test_scaling_comes_before_shifting(self) -> None:
        self.assertEqual(times(edited([caption(10, 20)], scale=0.5, shift=1)), [(6, 11)])

    def test_rounding_to_milliseconds_does_not_add_up(self) -> None:
        items = [caption(round(n * 0.337, 3), round((n + 1) * 0.337, 3)) for n in range(1000)]
        there = edited(items, None, shift=0.1)
        self.assertEqual(values(edited(values(there), None, shift=-0.1)), items)
        scaled = edited(items, None, scale=1 / 3)
        self.assertEqual(scaled.problems, [])
        for old, new in zip(items, values(scaled), strict=True):
            self.assertAlmostEqual(new["start"], old["start"] / 3, delta=0.000501)

    def test_word_times_move_with_their_caption(self) -> None:
        words = [{"text": "One", "start": 4}, {"text": "two", "start": 5}]
        result = edited([caption(4, 6, "One two", words=words)], shift=0.5, origin=5)
        moved = [{"text": "One", "start": 4}, {"text": "two", "start": 5.5}]
        self.assertEqual(values(result), [caption(4, 6.5, "One two", words=moved)])
        self.assertEqual(words[1]["start"], 5)

    def test_word_times_stretch_with_their_caption(self) -> None:
        words = [{"text": "One", "start": 4}, {"text": "two", "start": 5}]
        result = edited([caption(4, 6, "One two", words=words)], scale=0.5)
        stretched = [{"text": "One", "start": 2}, {"text": "two", "start": 2.5}]
        self.assertEqual((values(result), result.problems), ([caption(2, 3, "One two", words=stretched)], []))


class CheckTests(unittest.TestCase):
    def assert_problem(self, result: Result, *parts: str) -> None:
        self.assertEqual(len(result.problems), 1, result.problems)
        for part in parts:
            self.assertIn(part, result.problems[0])

    def test_a_word_that_leaves_its_place_is_named(self) -> None:
        words = [{"text": "One", "start": 4}, {"text": "two", "start": 5}]
        result = edited([caption(4, 6, "One two", words=words)], shift=-1.5, origin=5)
        self.assert_problem(result, "caption 1", "the word 'two' must start from 0:04.000")

    def test_times_outside_the_film_are_named(self) -> None:
        items = [caption(1, 2), caption(3, 4)]
        self.assert_problem(edited(items, shift=-1.5), "caption 1 (-0:00.500 to 0:00.500): starts before the film")
        self.assert_problem(edited(items, 5, shift=1.5), "caption 2 (0:04.500 to 0:05.500): ends after the film")

    def test_an_overlap_is_not_cut(self) -> None:
        self.assert_problem(edited([caption(1, 4), caption(5, 6)], shift=-2, origin=4.5), "caption 2", "overlaps")

    def test_a_time_shorter_than_a_millisecond_is_refused(self) -> None:
        self.assert_problem(edited([caption(1, 1.01)], scale=0.01), "caption 1", "ends before it starts")

    def test_broken_times_are_reported_with_the_old_numbers_before_a_merge(self) -> None:
        items = [caption(0, 0.2), caption(0.2, 0.4), caption(1, 2), caption(1.5, 3)]
        self.assert_problem(edited(items, shortest=1), "caption 4", "overlaps caption 3")


class MergeTests(unittest.TestCase):
    def assert_apart(self, items: list[Values], reason: str) -> None:
        result = edited(items, shortest=1)
        self.assertEqual(values(result), items)
        self.assertIn(reason, result.notes[0])

    def test_short_captions_join_the_following_ones_until_they_last_long_enough(self) -> None:
        texts = ["One", "two", "three", "four", "five", "six"]
        items = [caption(n * 0.4, (n + 1) * 0.4, text) for n, text in enumerate(texts)]
        result = edited(items, shortest=1)
        self.assertEqual([item["text"] for item in values(result)], ["One two three", "four five six"])
        self.assertEqual([part.numbers for part in result.parts], ["1 to 3", "4 to 6"])
        self.assertEqual((values(result)[0]["end"], result.notes), (items[2]["end"], []))

    def test_long_captions_stay_as_they_are(self) -> None:
        items = [caption(0, 1, " One "), caption(1, 2, "two")]
        self.assertEqual(values(edited(items, shortest=1)), items)

    def test_the_last_short_caption_joins_the_one_before(self) -> None:
        result = edited([caption(0, 1, "One"), caption(1, 1.3, "two")], shortest=1)
        self.assertEqual((values(result), result.notes), ([caption(0, 1.3, "One two")], []))

    def test_only_a_pause_of_a_spoken_sentence_is_closed(self) -> None:
        self.assertEqual(times(edited([caption(0, 0.5), caption(0.7, 1.5)], shortest=1)), [(0, 1.5)])
        self.assert_apart([caption(0, 0.5), caption(0.701, 1.5)], "caption 2 (a pause of 0.201 s is between them)")

    def test_two_speakers_are_never_joined(self) -> None:
        first = caption(0, 0.5, "Yes", speaker="Ola")
        reason = "one caption cannot hold the speaker of both"
        self.assert_apart([first, caption(0.5, 1.5, "No", speaker="Jan")], reason)
        self.assert_apart([first, caption(0.5, 1.5, "No")], reason)
        self.assert_apart([caption(0, 0.5, "Yes"), caption(0.5, 1.5, "No", speaker=None)], reason)
        for text in ("- No", "\N{EN DASH}No", ">> No", "JAN: No"):
            with self.subTest(text):
                self.assert_apart([caption(0, 0.5, "Yes"), caption(0.5, 1.5, text)], "a new speaker starts there")

    def test_equal_fields_are_kept_and_other_marks_stop_the_merge(self) -> None:
        same = {"speaker": "Ola", "color": "#FFFFFF"}
        joined = edited([caption(0, 0.5, "Yes", **same), caption(0.5, 1.5, "I do", **same)], shortest=1)
        self.assertEqual(values(joined), [caption(0, 1.5, "Yes I do", **same)])
        marked = [caption(0, 0.5, marks=[0]), caption(0.5, 1.5, marks=[0])]
        self.assert_apart(marked, "cannot hold the marks of both")

    def test_word_times_are_joined_only_when_both_captions_have_them(self) -> None:
        one, two = {"text": "One", "start": 0}, {"text": "two", "start": 0.5}
        joined = edited([caption(0, 0.5, "One", words=[one]), caption(0.5, 1.5, "two", words=[two])], shortest=1)
        self.assertEqual(values(joined), [caption(0, 1.5, "One two", words=[one, two])])
        reason = "only one of them has word times"
        self.assert_apart([caption(0, 0.5, "One", words=[one]), caption(0.5, 1.5, "two")], reason)

    def test_joined_text_uses_two_lines_at_most(self) -> None:
        self.assertEqual((CAPTION_LINE_LENGTH, MAX_CAPTION_LINES), (42, 2))
        for length, text in ((39, f"Hi {'a' * 39}"), (40, f"Hi\n{'a' * 40}"), (42, f"Hi\n{'a' * 42}")):
            with self.subTest(length):
                result = edited([caption(0, 0.5), caption(0.5, 9, "a" * length)], shortest=1)
                self.assertEqual([item["text"] for item in values(result)], [text])
        reason = "the text does not fit in 2 lines of 42 characters"
        self.assert_apart([caption(0, 0.5), caption(0.5, 9, "a" * 43)], reason)
        self.assert_apart([caption(0, 0.5, "One\ntwo"), caption(0.5, 9, "a" * 40)], reason)

    def test_joined_text_stays_readable(self) -> None:
        for letter, enough, limit in (("a", 20, 20), ("ż", 17, 17)):
            with self.subTest(letter):
                text = letter * (enough - 3)
                self.assertEqual(len(values(edited([caption(0, 0.5), caption(0.5, 1, text)], shortest=1))), 1)
                items = [caption(0, 0.5), caption(0.5, 1, f"{text}a")]
                needed = f"together {limit + 1} characters in 1.0 s, readers need {(limit + 1) / limit:.1f} s"
                self.assert_apart(items, needed)

    def test_captions_shorter_than_a_millisecond_do_not_stop_a_merge(self) -> None:
        items = [caption(1, 1.0002), caption(1.0002, 1.0004), caption(1.0004, 2)]
        self.assertEqual(values(edited(items, shortest=0.5)), [caption(1, 2, "Hi Hi Hi")])

    def test_a_fast_word_waits_for_the_ones_that_make_it_readable(self) -> None:
        items = [caption(0, 0.2, "Extraordinary"), caption(0.2, 0.4, "news"), caption(0.4, 1.4, "today")]
        self.assertEqual(values(edited(items, shortest=0.3)), [caption(0, 1.4, "Extraordinary news today")])

    def test_a_caption_that_stays_short_names_both_neighbours(self) -> None:
        items = [caption(0, 0.5, "A"), caption(1, 1.5, "B"), caption(3, 4, "C")]
        first, second = edited(items, shortest=1).notes
        self.assertEqual(
            first, "caption 1: still 0.5 s long, not joined with caption 2 (a pause of 0.5 s is between them)"
        )
        self.assertIn("caption 3 (a pause of 1.5 s is between them) or with caption 1 (a pause of 0.5 s", second)
        self.assertEqual(edited(items[:1], shortest=1).notes, ["caption 1: still 0.5 s long, the only caption"])

    def test_the_new_times_decide_about_the_merge(self) -> None:
        items = [caption(0, 1, "One"), caption(1, 2, "two")]
        self.assertEqual(values(edited(items, scale=0.5, shift=1, shortest=1)), [caption(1, 2, "One two")])


class FileTests(unittest.TestCase):
    def setUp(self) -> None:
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "captions.json"

    def write(self, **document: Any) -> None:
        self.path.write_text(json.dumps(document), encoding="utf-8")

    def test_unknown_fields_are_kept_and_named(self) -> None:
        self.write(captions=[caption(0, 1, "Zażółć", speaker="Ola")], language="pl")
        document = read(self.path)
        self.assertEqual(unknown_fields(document), ["language", "speaker"])
        save(self.path, document, apply(document, Edit(shift=1), None).parts)
        saved = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(saved, {"captions": [caption(1, 2, "Zażółć", speaker="Ola")], "language": "pl"})
        self.assertIn("Zażółć", self.path.read_text(encoding="utf-8"))

    def test_the_address_of_the_schema_is_no_unknown_field(self) -> None:
        self.assertEqual(unknown_fields({"$schema": "https://example.com/a.json", "captions": []}), [])

    def test_unknown_fields_of_words_are_kept_and_their_end_moves(self) -> None:
        word = {"text": "Hi", "start": 0.2, "end": 0.6, "score": 0.9}
        self.write(captions=[caption(0, 1, words=[word])])
        document = read(self.path)
        self.assertEqual(unknown_fields(document), ["words.end", "words.score"])
        moved = apply(document, Edit(shift=1), None)
        self.assertEqual(moved.problems, [])
        self.assertEqual(values(moved), [caption(1, 2, words=[word | {"start": 1.2, "end": 1.6}])])

    def test_files_that_cannot_be_edited_are_refused(self) -> None:
        wrong: tuple[tuple[Any, str], ...] = (
            ({"a": 1}, "captions must be a list"),
            ([caption(0, 1), 5], "captions item 2 must be an object"),
            ([{"start": 0, "text": "A"}], "captions item 1"),
            ([caption(0, 1, words=None)], "captions item 1: words must be a list"),
            ([caption(0, 1, words=[{"text": "Hi"}])], "captions item 1: words"),
            ([caption(0, 1, words=[{"text": "Hi", "start": float("nan")}])], "captions item 1: words"),
        )
        for items, message in wrong:
            with self.subTest(message):
                self.write(captions=items)
                with self.assertRaisesRegex(SpecError, message):
                    read(self.path)

    def test_a_new_backup_never_takes_the_name_of_an_older_one(self) -> None:
        self.write(captions=[caption(0, 1)])
        older = self.path.with_name("captions.backup-4.json")
        older.write_bytes(b"old")
        for number in (5, 6):
            before, document = self.path.read_bytes(), read(self.path)
            backup = save(self.path, document, apply(document, Edit(shift=1), None).parts)
            self.assertEqual((backup.name, backup.read_bytes()), (f"captions.backup-{number}.json", before))
        self.assertEqual(older.read_bytes(), b"old")
        self.assertEqual(len(list(self.path.parent.iterdir())), 4)

    def test_a_file_that_windows_holds_is_named_and_gets_no_backup(self) -> None:
        self.write(captions=[caption(0, 1)])
        document = read(self.path)
        with (
            mock.patch("reelskit.project.caption_edit.replacing", side_effect=PermissionError),
            self.assertRaisesRegex(PermissionError, "cannot save .*close the program that has it open"),
        ):
            save(self.path, document, apply(document, Edit(shift=1), None).parts)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_changes_list_old_and_new_times_of_changed_captions(self) -> None:
        items = [caption(0, 1), caption(1, 2, "One,\ntwo"), caption(2, 2.5, "and"), caption(2.5, 9, "three " * 7)]
        items.append(caption(9, 12, "four " * 9))
        document = {"captions": items}
        rows = [
            ("2", "0:01.000 to 0:02.000", "1:01.000 to 1:02.000", "One, two"),
            ("3 to 4", "0:02.000 to 0:09.000", "1:02.000 to 1:09.000", f"and{' three' * 7}"),
            ("5", "0:09.000 to 0:12.000", "1:09.000 to 1:12.000", "four four four four four four four fo..."),
        ]
        result = apply(document, Edit(shift=60, origin=1, shortest=0.8), None)
        self.assertEqual(changes(document, result.parts), rows)


class CommandTests(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(contextlib.chdir(self.enterContext(tempfile.TemporaryDirectory())))
        self.output = self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.errors = self.enterContext(contextlib.redirect_stderr(io.StringIO()))
        main(["init", "reel"])
        self.data = Path("work/projects/reel/data")
        self.target = self.data / "captions.json"
        for name, field in (("motion.json", "duration"), ("reel.json", "duration_s")):
            path = self.data / name
            path.write_text(json.dumps(json.loads(path.read_text(encoding="utf-8")) | {field: 30}), encoding="utf-8")
        self.write([caption(0.5, 1), caption(1, 3, "Second one"), caption(12, 14, "Third one")])

    def write(self, items: list[Values]) -> None:
        self.target.write_text(json.dumps({"captions": items}), encoding="utf-8")
        self.before = self.target.read_bytes()

    def captions(self, *options: str) -> int:
        return main(["captions", str(self.data.parent), *options])

    def assert_nothing_saved(self) -> None:
        self.assertEqual(self.target.read_bytes(), self.before)
        self.assertEqual([path for path in self.data.iterdir() if "captions" in path.name], [self.target])

    def test_captions_after_a_cut_move_and_the_old_version_is_kept(self) -> None:
        self.assertEqual(self.captions("--shift", "-0.4", "--from", "12"), 0)
        saved = json.loads(self.target.read_text(encoding="utf-8"))["captions"]
        self.assertEqual(saved, [caption(0.5, 1), caption(1, 3, "Second one"), caption(11.6, 13.6, "Third one")])
        self.assertEqual((self.data / "captions.backup-1.json").read_bytes(), self.before)
        self.assertRegex(self.output.getvalue(), r"3 +0:12\.000 to 0:14\.000 +0:11\.600 to 0:13\.600 +Third one")
        self.assertIn("1 of 3 captions changed", self.output.getvalue())
        self.assertEqual(self.captions(), 0)

    def test_dry_run_shows_the_result_and_saves_nothing(self) -> None:
        self.assertEqual(self.captions("--scale", "0.96", "--merge", "0.8", "--dry-run"), 0)
        self.assertRegex(self.output.getvalue(), r"1 to 2 +0:00\.500 to 0:03\.000 +0:00\.480 to 0:02\.880 +Hi Second")
        self.assertIn("3 captions became 2, only shown and not saved", self.output.getvalue())
        self.assert_nothing_saved()

    def test_dry_run_shows_every_change_and_every_warning(self) -> None:
        self.write([caption(n, n + 0.5, f"Word {n}, a fast one") for n in range(12)])
        self.assertEqual(self.captions("--shift", "0.25", "--merge", "0.6", "--dry-run"), 0)
        self.assertEqual(self.output.getvalue().count(", a fast one"), 12)
        self.assertEqual(self.errors.getvalue().count("still 0.5 s long"), 12)
        self.assertEqual(self.errors.getvalue().count("[WARN] result: caption"), 12)
        self.assertNotIn(" more", self.output.getvalue() + self.errors.getvalue())
        self.assert_nothing_saved()

    def test_a_second_speaker_in_a_joined_caption_can_be_seen(self) -> None:
        question, answer = "Did you check the sound on every phone?", "Jan: No, I did not."
        self.write([caption(0, 2.2, question), caption(2.2, 3.1, answer)])
        self.assertEqual(self.captions("--merge", "1", "--dry-run"), 0)
        self.assertIn(f"{question} {answer}\n", self.output.getvalue())

    def test_a_broken_result_is_not_saved(self) -> None:
        for options, message in (
            (("--shift", "-1"), "caption 1 (-0:00.500 to 0:00.000): starts before the film"),
            (("--scale", "2.5"), "caption 3 (0:30.000 to 0:35.000): ends after the film, which lasts 0:30.000"),
            (("--shift", "-10", "--from", "5"), "overlaps caption 2, 0:03.000 is its end"),
        ):
            with self.subTest(options):
                self.assertEqual(self.captions(*options), 1)
                self.assertIn(message, self.errors.getvalue())
                self.assert_nothing_saved()
        self.assertIn("nothing was saved. When a caption overlaps", self.errors.getvalue())

    def test_an_edit_without_an_effect_makes_no_backup(self) -> None:
        self.assertEqual(self.captions("--shift", "1", "--from", "20"), 0)
        self.assertIn("nothing to change", self.output.getvalue())
        self.assert_nothing_saved()

    def test_the_table_and_the_warnings_stay_short(self) -> None:
        self.write([caption(n, n + 0.5, f"Word {n}") for n in range(12)])
        self.assertEqual(self.captions("--shift", "0.25", "--merge", "0.6"), 0)
        self.assertIn("Word 9\nand 2 more\n", self.output.getvalue())
        self.assertNotIn("Word 10", self.output.getvalue())
        self.assertEqual(self.errors.getvalue().count("still 0.5 s long"), 10)
        self.assertIn("[WARN] and 2 more", self.errors.getvalue())

    def test_reading_time_and_unknown_fields_are_reported(self) -> None:
        self.write([caption(1, 2, "Twelve chars", speaker="Ola")])
        self.assertEqual(self.captions("--scale", "0.5"), 0)
        self.assertIn("does not know, they stay as they are: speaker", self.errors.getvalue())
        self.assertIn("result: caption 1 (0:00.500 to 0:01.000): 12 characters in 0.5 s", self.errors.getvalue())

    def test_options_that_do_not_fit_together_are_refused(self) -> None:
        Path("text.srt").write_text("1\n00:00:01,000 --> 00:00:02,000\nHi\n", encoding="utf-8")
        for options, message in (
            (("--from", "3", "--merge", "1"), "--from needs --shift or --scale"),
            (("--dry-run",), "--dry-run needs --shift, --scale or --merge"),
            (("text.srt", "--shift", "1"), "import text.srt first without them"),
            (("--replace", "--merge", "1"), "--replace belongs to an import"),
        ):
            with self.subTest(options):
                self.assertEqual(self.captions(*options), 2)
                self.assertIn(message, self.errors.getvalue())
        self.assert_nothing_saved()

    def test_a_project_without_captions_is_explained(self) -> None:
        self.target.unlink()
        self.assertEqual(self.captions("--shift", "1"), 2)
        self.assertIn("captions.json, import an SRT", self.errors.getvalue())

    def test_numbers_that_make_no_sense_are_refused(self) -> None:
        for option, text, message in (
            ("--shift", "0,4", "must be a number such as 0.4, not '0,4'"),
            ("--shift", "nan", "must be a number"),
            ("--scale", "0", "must be more than 0"),
            ("--merge", "-1", "must be more than 0"),
            ("--from", "-1", "must be 0 or more"),
        ):
            with self.subTest(option=option, text=text):
                with self.assertRaises(SystemExit):
                    self.captions(option, text)
                self.assertIn(message, self.errors.getvalue())
