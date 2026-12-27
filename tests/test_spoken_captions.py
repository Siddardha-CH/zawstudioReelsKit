import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from reelskit.cli import spoken_captions as command
from reelskit.cli.app import main
from reelskit.project import spoken_captions
from reelskit.project.captions import Caption, Word, load, text_problems, timing_problems
from reelskit.sound.words import SpokenWord
from support import touch


def spoken(text: str, start: float = 0, length: float = 0.4) -> list[SpokenWord]:
    """Say the words one after another. A number in the text is a pause of that many seconds."""
    words, at = [], start
    for part in text.split():
        try:
            at += float(part)
        except ValueError:
            words.append(SpokenWord(part, round(at, 3), round(at + length, 3)))
            at += length
    return words


class CaptionTests(unittest.TestCase):
    def texts(self, text: str) -> list[str]:
        captions = spoken_captions.from_words(spoken(text))
        self.assertEqual(text_problems(captions) + timing_problems(captions, None), [])
        return [caption.text for caption in captions]

    def test_blocks_are_short_and_follow_the_sentences(self) -> None:
        for text, blocks in (
            ("Come by today! We open at nine.", ["Come by today!", "We open at nine."]),
            ("I am at home now.", ["I am at home now."]),
            ("We sell very good bread and cake.", ["We sell very", "good bread", "and cake."]),
            ("Is it „true”? Yes… “No.” Fine", ["Is it „true”?", "Yes…", "“No.”", "Fine"]),
            ("one two 0.6 three", ["one two", "three"]),
            ("one two 0.3 three", ["one two three"]),
            ("Donaudampfschifffahrtsgesellschaft is long", ["Donaudampfschifffahrtsgesellschaft", "is long"]),
        ):
            with self.subTest(text):
                self.assertEqual(self.texts(text), blocks)

    def test_every_word_keeps_its_time(self) -> None:
        words = [SpokenWord("First", 0.5, 0.8), SpokenWord("words", 0.8, 1.25)]
        expected = Caption(0.5, 1.75, "First words", (Word("First", 0.5, 0.8), Word("words", 0.8, 1.25)))
        self.assertEqual(spoken_captions.from_words(words), [expected])
        self.assertEqual(spoken_captions.from_words([]), [])

    def test_caption_stays_until_the_next_one_but_not_longer_than_a_pause(self) -> None:
        captions = spoken_captions.from_words(spoken("One. 0.2 Two. 0.5 Three. 3 Four."))
        times = [(caption.start, caption.end) for caption in captions]
        self.assertEqual(times, [(0, 0.6), (0.6, 1.5), (1.5, 2.4), (4.9, 5.8)])

    def test_words_move_to_the_times_of_the_film(self) -> None:
        captions = spoken_captions.from_words(spoken("One. Two. Three. Four."), start_s=0.6, film_s=0.9)
        self.assertEqual(
            [(caption.text, caption.start, caption.end) for caption in captions][:2],
            [
                ("Two.", 0, 0.2),
                ("Three.", 0.2, 0.6),
            ],
        )
        self.assertEqual(captions[2].end, 0.9)
        self.assertEqual(captions[2].words, (Word("Four.", 0.6, 0.9),))
        self.assertEqual(timing_problems(captions, 0.9), [])

    def test_words_after_the_film_are_left_to_the_check(self) -> None:
        captions = spoken_captions.from_words(spoken("One. 2 Two."), film_s=2)
        self.assertEqual([caption.end for caption in captions], [0.9, 2.8])
        problems = timing_problems(captions, 2)
        self.assertEqual(problems, ["caption 2 (0:02.400 to 0:02.800): ends after the film, which lasts 0:02.000"])


class ProjectTests(unittest.TestCase):
    """A stand-in finds the words, so no test needs a speech model or ffmpeg."""

    def setUp(self) -> None:
        self.enterContext(contextlib.chdir(self.enterContext(tempfile.TemporaryDirectory())))
        self.output = self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.errors = self.enterContext(contextlib.redirect_stderr(io.StringIO()))
        main(["init", "reel"])
        self.project = Path("work/projects/reel")
        self.target = self.project / "data" / "captions.json"
        self.recording = touch(Path("voice.wav"))
        self.prepare = self.enterContext(mock.patch("reelskit.cli.speech.prepare", return_value=True))
        self.words = self.enterContext(mock.patch.object(command, "find_words", return_value=spoken("Come by today!")))

    def captions(self, *options: str) -> int:
        return main(["captions", str(self.project), "--from-audio", "voice.wav", *options])

    def film(self, **fields: Any) -> None:
        (self.project / "data" / "motion.json").unlink(missing_ok=True)
        touch(self.project / "data" / "film.json", json.dumps({"duration_s": 4} | fields).encode())

    def test_recording_becomes_captions_with_word_times(self) -> None:
        self.assertEqual(self.captions("--language", "en"), 0)
        self.words.assert_called_once_with(self.recording, "small", "en")
        self.prepare.assert_called_once_with("small", agreed=False)
        content = json.loads(self.target.read_text(encoding="utf-8"))
        words = [{"text": "Come", "start": 0, "end": 0.4}, {"text": "by", "start": 0.4, "end": 0.8}]
        words.append({"text": "today!", "start": 0.8, "end": 1.2})
        self.assertEqual(content, {"captions": [{"start": 0, "end": 1.7, "text": "Come by today!", "words": words}]})
        self.assertIn("Listening to voice.wav on this computer", self.output.getvalue())
        self.assertEqual(main(["captions", str(self.project)]), 0)

    def test_older_captions_are_never_lost(self) -> None:
        old = b'{"captions": [{"start": 0, "end": 1, "text": "My own words"}]}'
        touch(self.target, old)
        self.assertEqual(self.captions(), 2)
        self.assertIn("holds other captions, add --replace", self.errors.getvalue())
        self.prepare.assert_not_called()
        self.words.assert_not_called()
        self.assertEqual(self.target.read_bytes(), old)
        self.assertEqual(self.captions("--replace"), 0)
        self.assertEqual(self.target.with_name("captions.backup-1.json").read_bytes(), old)
        self.assertEqual([caption.text for caption in load(self.target)], ["Come by today!"])

    def test_refused_download_changes_nothing(self) -> None:
        self.prepare.return_value = False
        self.assertEqual(self.captions("--model", "tiny", "--yes"), 1)
        self.prepare.assert_called_once_with("tiny", agreed=True)
        self.words.assert_not_called()
        self.assertFalse(self.target.exists())

    def test_result_with_wrong_times_is_saved_and_reported(self) -> None:
        self.words.return_value = spoken("Come by today! 5 Bye.")
        self.assertEqual(self.captions(), 1)
        self.assertIn("caption 2 (0:06.200 to 0:06.600): ends after the film", self.errors.getvalue())
        self.assertIn("2 captions imported to", self.output.getvalue())
        self.assertEqual(len(load(self.target)), 2)

    def test_recording_without_words_is_an_error(self) -> None:
        self.words.return_value = []
        self.assertEqual(self.captions(), 2)
        self.assertIn("no words found in voice.wav, check its sound", self.errors.getvalue())
        self.recording.unlink()
        self.assertEqual(self.captions(), 2)
        self.assertIn("the file does not exist: voice.wav", self.errors.getvalue())
        self.assertFalse(self.target.exists())

    def test_options_that_have_no_effect_are_refused(self) -> None:
        for options, problem in (
            (("--model", "tiny"), "work only with --from-audio"),
            (("--yes",), "work only with --from-audio"),
            (("--from-audio", "voice.wav", "--shift", "1"), "--from-audio works alone"),
            (("text.srt", "--from-audio", "voice.wav"), "--from-audio works alone"),
        ):
            with self.subTest(options=options):
                errors = self.enterContext(contextlib.redirect_stderr(io.StringIO()))
                self.assertEqual(main(["captions", str(self.project), *options]), 2)
                self.assertIn(problem, errors.getvalue())
        self.words.assert_not_called()

    def test_captions_start_where_the_film_starts_the_recording(self) -> None:
        for field in ("voice", "audio", "music"):
            with self.subTest(field):
                self.film(**{field: {"file": "work/../voice.wav", "start_s": 0.4}})
                self.assertEqual(spoken_captions.start_second(self.project, self.recording), 0.4)
        self.assertEqual(self.captions(), 0)
        self.assertEqual([(word.text, word.start) for word in load(self.target)[0].words], [("by", 0), ("today!", 0.4)])

    def test_other_recordings_start_with_the_film(self) -> None:
        self.assertEqual(spoken_captions.start_second(self.project, self.recording), 0)
        self.film(voice={"file": "other.wav", "start_s": 3})
        self.assertEqual(spoken_captions.start_second(self.project, self.recording), 0)


if __name__ == "__main__":
    unittest.main()
