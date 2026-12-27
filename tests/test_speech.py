import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from reelskit.cli import speech as speech_options
from reelskit.cli.app import main
from reelskit.sound import speech, speech_filter, speech_model
from reelskit.sound.speech_model import MODELS
from reelskit.sound.words import SpokenWord
from support import touch

WORDS = [SpokenWord("Hello", 1, 1.4), SpokenWord("there.", 1.4, 1.4)]


class FindWordsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(contextlib.chdir(self.enterContext(tempfile.TemporaryDirectory())))
        self.enterContext(mock.patch.object(speech, "require_ffmpeg"))
        self.ffmpeg = self.enterContext(mock.patch.object(speech, "run_ffmpeg", return_value=b"sound"))
        self.recording = touch(Path("voice.mp3"))

    def test_model_by_name_uses_the_package(self) -> None:
        folder = mock.patch.object(speech_model, "require", return_value=Path("cache"))
        with folder as require, mock.patch.object(speech_model, "transcribe", return_value=WORDS) as transcribe:
            found = speech.find_words(self.recording)
        require.assert_called_once_with("small")
        transcribe.assert_called_once_with(b"sound", Path("cache"), None)
        self.assertEqual(found, [WORDS[0], SpokenWord("there.", 1.4, 1.41)])

    def test_model_file_uses_the_filter_of_ffmpeg(self) -> None:
        touch(Path("ggml.bin"))
        ready = mock.patch.object(speech_filter, "require")
        with ready, mock.patch.object(speech_filter, "transcribe", return_value=[]) as transcribe:
            self.assertEqual(speech.find_words(self.recording, "ggml.bin", "pl"), [])
        transcribe.assert_called_once_with(b"sound", 16_000, Path("ggml.bin"), "pl")
        self.assertTrue(speech.uses_filter("ggml.bin"))

    def test_published_name_wins_over_a_file(self) -> None:
        touch(Path("tiny"))
        self.assertFalse(speech.uses_filter("tiny"))
        self.assertTrue(speech.uses_filter("./tiny"))

    def test_recording_is_decoded_for_the_model(self) -> None:
        speech._samples(self.recording)
        arguments = [str(argument) for argument in self.ffmpeg.call_args.args]
        sound = ["-vn", "-af", "aresample=16000:first_pts=0", "-ac", "1", "-f", "f32le", "-"]
        self.assertEqual(arguments[-8:], sound)
        self.assertTrue(any(argument.endswith("voice.mp3") for argument in arguments[:-8]), arguments)

    def test_recording_without_sound_is_named(self) -> None:
        self.ffmpeg.side_effect = RuntimeError("ffmpeg failed: Output file does not contain any stream")
        with self.assertRaisesRegex(ValueError, r"^cannot read any sound from voice\.mp3$"):
            speech._samples(self.recording)
        with self.assertRaisesRegex(FileNotFoundError, r"^the file does not exist: other\.wav$"):
            speech._samples(Path("other.wav"))


class PrepareTests(unittest.TestCase):
    """A model comes to this computer only after a clear yes."""

    def setUp(self) -> None:
        self.output = self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.missing = self.enterContext(mock.patch.object(speech_model, "to_download", return_value=MODELS["small"]))
        self.download = self.enterContext(mock.patch.object(speech_model, "download"))

    def prepare(self, answer: str | None, *, agreed: bool = False) -> bool:
        reply = EOFError if answer is None else [answer]
        with mock.patch("builtins.input", side_effect=reply) as self.asked:
            return speech_options.prepare("small", agreed=agreed)

    def test_only_a_yes_starts_the_download(self) -> None:
        for answer, agreed in (("y", True), ("Yes", True), ("n", False), ("", False), ("small", False)):
            with self.subTest(answer=answer):
                self.download.reset_mock()
                self.assertIs(self.prepare(answer), agreed)
                self.assertEqual(self.download.call_count, int(agreed))
        question = self.asked.call_args.args[0]
        for part in ("486 MB", "https://huggingface.co/Systran/faster-whisper-small", "MIT", "stays on this computer"):
            self.assertIn(part, question)
        self.assertIn("Nothing was downloaded. Answer y or add --yes", self.output.getvalue())

    def test_nobody_to_answer_means_no_download(self) -> None:
        with self.assertRaisesRegex(ValueError, "^nothing was downloaded, because nobody answered the question"):
            self.prepare(None)
        self.download.assert_not_called()

    def test_option_answers_the_question(self) -> None:
        self.assertTrue(self.prepare(None, agreed=True))
        self.asked.assert_not_called()
        self.download.assert_called_once_with(MODELS["small"], is_quiet=False)

    def test_model_that_is_here_needs_no_question(self) -> None:
        self.missing.return_value = None
        self.assertTrue(self.prepare(None))
        with mock.patch.object(speech_options, "uses_filter", return_value=True):
            self.assertTrue(self.prepare(None))
        self.missing.assert_called_once_with("small")
        self.download.assert_not_called()

    def test_language_is_a_code(self) -> None:
        errors = self.enterContext(contextlib.redirect_stderr(io.StringIO()))
        for text in ("English", "EN", "e", ""):
            with self.subTest(text), self.assertRaises(SystemExit):
                main(["captions", "reel", "--from-audio", "a.wav", "--language", text])
        self.assertIn("must be a language code such as en or pl, not 'English'", errors.getvalue())


if __name__ == "__main__":
    unittest.main()
