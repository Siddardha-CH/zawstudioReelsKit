import contextlib
import os
import tempfile
import unittest
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any
from unittest import mock

from reelskit.sound import speech_model
from reelskit.sound.speech_model import MODELS
from reelskit.sound.words import SpokenWord
from support import touch

FILES = ("config.json", "model.bin", "tokenizer.json", "vocabulary.txt")
COMMIT = "[0-9a-f]{40}"


class Hub(ModuleType):
    """Stands in for huggingface_hub. ``folder`` is what it has on this computer, None means nothing."""

    def __init__(self, folder: Path | None = None, loaded: Path | Exception | None = None) -> None:
        super().__init__("huggingface_hub")
        self.folder, self.loaded = folder, loaded
        self.calls: list[dict[str, Any]] = []
        self.utils = mock.Mock()

    def snapshot_download(self, repository: str, **options: Any) -> str:
        self.calls.append({"repository": repository} | options)
        found = self.folder if options["local_files_only"] else self.loaded
        if isinstance(found, Exception):
            raise found
        if found is None:
            raise FileNotFoundError("not in the cache")
        return str(found)


def model_folder(folder: Path, files: Sequence[str] = FILES) -> Path:
    folder.mkdir()
    for name in files:
        touch(folder / name)
    return folder


class ModelTests(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(contextlib.chdir(self.enterContext(tempfile.TemporaryDirectory())))
        self.enterContext(mock.patch.dict(os.environ))
        self.enterContext(mock.patch.object(speech_model, "missing_packages", return_value=[]))
        self.folder = model_folder(Path("cache"))

    def use(self, hub: Hub) -> Hub:
        self.enterContext(mock.patch.dict("sys.modules", huggingface_hub=hub))
        return hub

    def test_every_model_has_a_fixed_commit_of_its_repository(self) -> None:
        self.assertIn(speech_model.DEFAULT, MODELS)
        for name, model in MODELS.items():
            with self.subTest(name):
                self.assertRegex(model.commit, f"^{COMMIT}$")
                self.assertEqual(model.repository, f"Systran/faster-whisper-{name}")

    def test_model_on_this_computer_is_found_without_the_network(self) -> None:
        hub = self.use(Hub(self.folder))
        self.assertIsNone(speech_model.to_download("tiny"))
        self.assertEqual(speech_model.require("tiny"), self.folder)
        for call in hub.calls:
            self.assertTrue(call["local_files_only"])
            self.assertEqual(call["revision"], MODELS["tiny"].commit)
            self.assertIs(call["token"], False)
        self.assertEqual(os.environ["HF_HUB_DISABLE_TELEMETRY"], "1")

    def test_missing_or_incomplete_model_waits_for_a_download(self) -> None:
        for folder in (None, model_folder(Path("half"), FILES[:-1]), model_folder(Path("bare"), FILES[:2])):
            with self.subTest(folder=folder):
                self.use(Hub(folder))
                self.assertEqual(speech_model.to_download("tiny"), MODELS["tiny"])
                with self.assertRaisesRegex(FileNotFoundError, "tiny is not on this computer yet"):
                    speech_model.require("tiny")

    def test_download_asks_the_network_only_for_the_model(self) -> None:
        hub = self.use(Hub(loaded=self.folder))
        speech_model.download(MODELS["base"])
        hub.utils.disable_progress_bars.assert_not_called()
        self.assertEqual([call["local_files_only"] for call in hub.calls], [False])
        self.assertEqual(hub.calls[0]["repository"], "Systran/faster-whisper-base")
        speech_model.download(MODELS["base"], is_quiet=True)
        hub.utils.disable_progress_bars.assert_called_once()

    def test_failed_download_is_explained(self) -> None:
        for loaded, reason in (
            (ConnectionError("no route"), "no route"),
            (ValueError("not a system error"), "not a system error"),
            (model_folder(Path("half"), FILES[:3]), "some of its files are missing"),
        ):
            with self.subTest(reason):
                self.use(Hub(loaded=loaded))
                with self.assertRaisesRegex(RuntimeError, f"^the speech model tiny was not downloaded: {reason}$"):
                    speech_model.download(MODELS["tiny"])

    def test_own_model_is_a_complete_folder(self) -> None:
        self.assertEqual(speech_model.require("cache"), self.folder)
        self.assertIsNone(speech_model.to_download("cache"))
        model_folder(Path("half"), FILES[:2])
        with self.assertRaisesRegex(ValueError, "^half is not a complete speech model, it needs the files config"):
            speech_model.require("half")
        with self.assertRaisesRegex(ValueError, r"^unknown speech model: big\. Use one of: tiny, base, small, "):
            speech_model.require("big")

    def test_published_name_wins_over_a_folder(self) -> None:
        model_folder(Path("tiny"))
        self.use(Hub())
        self.assertEqual(speech_model.to_download("tiny"), MODELS["tiny"])
        self.assertIsNone(speech_model.to_download("./tiny"))


class PackageTests(unittest.TestCase):
    def test_missing_packages_come_with_the_install_command(self) -> None:
        with mock.patch("importlib.util.find_spec", return_value=None):
            self.assertEqual(speech_model.missing_packages(), ["faster-whisper", "huggingface_hub"])
            with self.assertRaisesRegex(RuntimeError, r"^missing packages: faster-whisper, .+\[speech\]\"$"):
                speech_model.require("tiny")


class TranscribeTests(unittest.TestCase):
    """The recognition runs with a stand-in for faster-whisper and numpy, which are optional packages."""

    def setUp(self) -> None:
        self.recognizer = mock.Mock(supported_languages=["en", "pl"])
        library, numpy = ModuleType("faster_whisper"), ModuleType("numpy")
        self.build = mock.Mock(return_value=self.recognizer)
        vars(library)["WhisperModel"] = self.build
        vars(numpy)["frombuffer"] = lambda samples, kind: (samples, kind)
        self.enterContext(mock.patch.dict("sys.modules", faster_whisper=library, numpy=numpy))

    def words(self, *segments: Sequence[tuple[str, float, float]] | None) -> list[SpokenWord]:
        pieces = [
            None if words is None else [SimpleNamespace(word=text, start=start, end=end) for text, start, end in words]
            for words in segments
        ]
        found = iter([SimpleNamespace(words=words) for words in pieces])
        self.recognizer.transcribe.return_value = (found, None)
        return speech_model.transcribe(b"sound", Path("folder"), "en")

    def test_model_runs_on_the_processor_with_word_times(self) -> None:
        self.assertEqual(self.words(), [])
        self.build.assert_called_once_with("folder", device="cpu", compute_type="int8")
        self.recognizer.transcribe.assert_called_once_with(
            (b"sound", "<f4"), language="en", word_timestamps=True, vad_filter=True
        )

    def test_pieces_of_a_word_are_joined(self) -> None:
        found = self.words([(" Our", 0, 0.3), (" well", 0.3, 0.6), ("-known", 0.6, 0.9), (" shop.", 1, 1.4)])
        self.assertEqual([word.text for word in found], ["Our", "well-known", "shop."])
        self.assertEqual(found[1], SpokenWord("well-known", 0.3, 0.9))

    def test_every_segment_starts_a_word(self) -> None:
        found = self.words([("Zażółć", 0, 1)], None, [], [("gęślą", 1, 2), (" jaźń", 2, 3)])
        self.assertEqual([word.text for word in found], ["Zażółć", "gęślą", "jaźń"])

    def test_unknown_language_is_refused(self) -> None:
        with self.assertRaisesRegex(ValueError, "does not know the language 'xx'"):
            speech_model.transcribe(b"", Path("folder"), "xx")
        self.recognizer.transcribe.assert_not_called()


if __name__ == "__main__":
    unittest.main()
