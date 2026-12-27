import unittest
from array import array
from pathlib import Path
from unittest import mock

from reelskit.sound import speech_filter
from reelskit.sound.words import SpokenWord

HELP = "Filter whisper\n  Transcribe audio using whisper.cpp.\n   max_len           <int>        ..F....A...\n"
NEW_HELP = f"{HELP}   translate         <boolean>    ..F....A...\n"
SECOND = array("f", [0.5]).tobytes() * 16_000


class BuildTests(unittest.TestCase):
    def check(self, output: str) -> str:
        with mock.patch("subprocess.run", return_value=mock.Mock(stdout=output)):
            return speech_filter.shortcoming()

    def test_only_a_filter_with_word_times_is_accepted(self) -> None:
        self.assertEqual(self.check(NEW_HELP), "")
        self.assertEqual(self.check(HELP), "the whisper filter of this ffmpeg has no word times")
        self.assertEqual(self.check("Unknown filter 'whisper'.\n"), "this build of ffmpeg has no whisper filter")

    def test_missing_filter_names_both_ways_out(self) -> None:
        no_filter = mock.patch.object(speech_filter, "shortcoming", return_value="this build has none")
        self.enterContext(mock.patch.object(speech_filter, "require_ffmpeg"))
        advice = r"^this build has none\. Use ffmpeg 9\.0 or newer .+ or --model"
        with no_filter, self.assertRaisesRegex(RuntimeError, advice):
            speech_filter.require()


class TranscribeTests(unittest.TestCase):
    def transcribe(self, *lines: str, samples: bytes = SECOND, model: str = "ggml.bin") -> list[SpokenWord]:
        output = "\r\n".join(lines).encode()
        with mock.patch.object(speech_filter, "run_ffmpeg", return_value=output) as run:
            found = speech_filter.transcribe(samples, 16_000, Path("models") / model, None)
        self.filter = next(argument for argument in run.call_args.args if argument.startswith("whisper="))
        self.assertEqual(run.call_args.kwargs, {"data": samples, "folder": Path("models")})
        return found

    def test_each_line_is_a_word(self) -> None:
        found = self.transcribe(
            '{"start":100,"end":220,"text":"Zażółć","language":"pl"}',
            '{"start":220,"end":940,"text":" gęślą"}',
        )
        self.assertEqual(found, [SpokenWord("Zażółć", 0.1, 0.22), SpokenWord("gęślą", 0.22, 0.94)])

    def test_text_that_is_not_escaped_is_read(self) -> None:
        for text in ('"No,"', "C:\\new", 'a","end":5,"text":"b', "{x}"):
            with self.subTest(text):
                for tail in ("", ',"language":"en"'):
                    found = self.transcribe(f'{{"start":0,"end":1000,"text":"{text}"{tail}}}')
                    self.assertEqual(found, [SpokenWord(text, 0, 1)])

    def test_pauses_are_not_heard_and_words_keep_their_times(self) -> None:
        samples = b"\0" * len(SECOND) * 2 + SECOND
        line = '{"start":100,"end":500,"text":"Late"}'
        with mock.patch.object(speech_filter, "run_ffmpeg", return_value=line.encode()) as run:
            found = speech_filter.transcribe(samples, 16_000, Path("ggml.bin"), None)
        self.assertLess(len(run.call_args.kwargs["data"]), len(SECOND) * 1.1)
        self.assertEqual(
            [(word.text, round(word.start, 3), round(word.end, 3)) for word in found], [("Late", 2.04, 2.44)]
        )

    def test_silence_needs_no_model(self) -> None:
        with mock.patch.object(speech_filter, "run_ffmpeg") as run:
            self.assertEqual(speech_filter.transcribe(b"\0" * 4_000, 16_000, Path("ggml.bin"), None), [])
        run.assert_not_called()

    def test_other_lines_are_not_words(self) -> None:
        self.assertEqual(self.transcribe("", "whisper_init: loading"), [])

    def test_filter_hears_the_whole_recording_at_once(self) -> None:
        for seconds, queue in ((1, 2), (20, 21)):
            with self.subTest(seconds):
                self.transcribe(samples=SECOND * seconds)
                self.assertIn(f":language=auto:queue={queue}:use_gpu=0:max_len=1:", self.filter)
        with mock.patch.object(speech_filter, "LONGEST_PART_S", 5):
            self.transcribe(samples=SECOND * 9)
        self.assertIn(":queue=5:", self.filter)

    def test_special_characters_of_the_model_file_are_escaped_twice(self) -> None:
        for name, escaped in (
            ("my model.bin", "my model.bin"),
            ("it's.bin", r"it\\\'s.bin"),
            ("a,b;[c].bin", r"a\,b\;\[c\].bin"),
        ):
            with self.subTest(name):
                self.transcribe(model=name)
                self.assertTrue(self.filter.startswith(f"whisper=model={escaped}:language="), self.filter)
        self.assertEqual(speech_filter._escaped("a:b.bin"), r"a\\:b.bin")

    def test_unknown_language_is_not_a_result(self) -> None:
        line = '{"start":0,"end":1000,"text":"no","language":"unknown"}'
        self.enterContext(mock.patch.object(speech_filter, "run_ffmpeg", return_value=line.encode()))
        with self.assertRaisesRegex(ValueError, "does not know the language 'xx'"):
            speech_filter.transcribe(SECOND, 16_000, Path("ggml.bin"), "xx")


if __name__ == "__main__":
    unittest.main()
