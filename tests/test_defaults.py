import contextlib
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from reelskit import defaults
from reelskit.defaults import BUILT_IN, SETTINGS, Value, choose, load
from reelskit.delivery.profiles import PLATFORMS
from reelskit.schema import SpecError
from support import touch

EVERYTHING = """\
platform = "tiktok"
quality = "draft"
workers = 2
language = "en-US"
output = "films"
"""


class DefaultsCase(unittest.TestCase):
    def setUp(self) -> None:
        folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.repository, self.home = folder / "repository", folder / "home"
        self.repository.mkdir()
        self.home.mkdir()
        self.enterContext(contextlib.chdir(self.repository))
        self.enterContext(mock.patch.object(defaults, "user_folder", return_value=self.home))

    def write(self, text: str, folder: Path | None = None) -> None:
        touch((folder or self.repository) / "reels.toml", text.encode())

    def assert_refused(self, text: str, *problems: str) -> None:
        self.write(text)
        with self.assertRaises(SpecError) as caught:
            load()
        self.assertEqual(caught.exception.problems, list(problems))


class SourceTests(DefaultsCase):
    def test_everything_works_without_a_file(self) -> None:
        found = load()
        self.assertEqual(found.values, {name: Value(setting.built_in, BUILT_IN) for name, setting in SETTINGS.items()})
        self.assertEqual((found.files, found.warnings), ((), ()))
        with mock.patch.object(defaults, "user_folder", return_value=None):
            self.assertEqual(load().values, found.values)

    def test_each_source_wins_over_the_next_one(self) -> None:
        option, project = ("master", "your choice"), ("draft", "set in reel.json")
        nothing = ((None, "your choice"), (None, "set in reel.json"))
        self.assertEqual(choose("quality", *nothing), Value("standard", "built-in value"))
        self.write('quality = "draft"', self.home)
        self.assertEqual(choose("quality", *nothing), Value("draft", "set in ~/reels.toml"))
        self.write('quality = "master"')
        self.assertEqual(choose("quality", *nothing), Value("master", "set in reels.toml"))
        self.assertEqual(choose("quality", nothing[0], project), Value(*project))
        self.assertEqual(choose("quality", option, project), Value(*option))

    def test_files_complete_each_other(self) -> None:
        self.write("workers = 2\nquality = 'draft'", self.home)
        self.write("workers = 3")
        found = load()
        self.assertEqual(found.values["workers"], Value(3, "set in reels.toml"))
        self.assertEqual(found.values["quality"], Value("draft", "set in ~/reels.toml"))
        self.assertEqual(found.files, (Path("reels.toml"), self.home / "reels.toml"))

    def test_file_in_the_user_folder_is_read_once_when_reels_runs_there(self) -> None:
        self.write("workers = 2", self.home)
        with contextlib.chdir(self.home):
            self.assertEqual(load().values["workers"], Value(2, "set in reels.toml"))
            self.assertEqual(load().files, (Path("reels.toml"),))


class ValueTests(DefaultsCase):
    def test_every_setting_is_read(self) -> None:
        self.write(EVERYTHING)
        values = {name: value.value for name, value in load().values.items()}
        expected = {"platform": "tiktok", "quality": "draft", "workers": 2, "language": "en-US"}
        self.assertEqual(values, expected | {"output": Path("films")})
        self.assertEqual(set(values), set(SETTINGS))

    def test_file_with_a_byte_order_mark_is_read(self) -> None:
        touch(self.repository / "reels.toml", b"\xef\xbb\xbfworkers = 2\r\n")
        self.assertEqual(load().values["workers"].value, 2)

    def test_output_starts_at_the_folder_of_its_file(self) -> None:
        self.write("output = 'my films'", self.home)
        self.assertEqual(load().values["output"].value, self.home / "my films")
        self.write(f"output = '{self.home}'")
        self.assertEqual(load().values["output"].value, self.home)
        self.write("output = '~/films'")
        self.assertEqual(load().values["output"].value, self.home / "films")
        self.write("output = './~films'")
        self.assertEqual(load().values["output"].value, Path("~films"))
        message = "write ~/ for your user folder or the whole path"
        self.assert_refused("output = '~somebody/films'", f"reels.toml: output cannot start with ~somebody, {message}")
        with mock.patch.object(defaults, "user_folder", return_value=None):
            self.assert_refused("output = '~/films'", f"reels.toml: output cannot start with ~, {message}")

    def test_languages(self) -> None:
        for language in ("pl", "en-US", "fil", "zh-Hant-TW", "es-419"):
            with self.subTest(language):
                self.write(f'language = "{language}"')
                self.assertEqual(load().values["language"].value, language)
        message = 'reels.toml: language must be a language code, such as "pl" or "en-US"'
        for language in ('"polish"', '"PL"', '"en_US"', '""', "1"):
            with self.subTest(language):
                self.assert_refused(f"language = {language}", message)

    def test_wrong_values_are_reported_together_and_with_their_file(self) -> None:
        self.write("workers = 1.5", self.home)
        self.assert_refused(
            'platform = "vimeo"\nquality = "best"\nworkers = 0\noutput = ""',
            "~/reels.toml: workers must be a whole number, 1 or more",
            f"reels.toml: unknown platform 'vimeo'. Available: {', '.join(PLATFORMS)}",
            "reels.toml: unknown quality 'best'. Available: draft, standard, master",
            "reels.toml: workers must be a whole number, 1 or more",
            "reels.toml: output must be a folder, written with / or in single quotes, such as 'D:\\films'",
        )
        self.write("", self.home)
        self.assert_refused("[platform]\na = 1", "reels.toml: platform must be a name in quotes")
        self.assert_refused("workers = true", "reels.toml: workers must be a whole number, 1 or more")

    def test_windows_folder_in_double_quotes_is_explained(self) -> None:
        """TOML reads ``\\f`` as a form feed and refuses ``\\m``, so both spellings of the mistake need help."""
        folder = "output must be a folder, written with / or in single quotes, such as 'D:\\films'"
        self.assert_refused('output = "D:\\films"', f"reels.toml: {folder}")
        self.write('output = "D:\\my films"')
        with self.assertRaisesRegex(SpecError, r"^reels.toml: invalid TOML: .+ a Windows folder with / or in single"):
            load()

    def test_unreadable_files(self) -> None:
        self.write("platform = tiktok")
        with self.assertRaisesRegex(SpecError, r"^reels.toml: invalid TOML: .+line 1.+ Write a text in quotes"):
            load()
        touch(self.repository / "reels.toml", 'output = "żółw"'.encode("cp1250"))
        with self.assertRaisesRegex(SpecError, "^reels.toml: is not saved as UTF-8, save it again with the UTF-8"):
            load()


class NameTests(DefaultsCase):
    def test_unknown_name_gives_a_warning_with_the_closest_match(self) -> None:
        self.write('platfrom = "tiktok"\nWorkers = 2\nzzz = 1\nquality = "draft"')
        found = load()
        self.assertEqual(
            found.warnings,
            (
                "reels.toml: unknown name platfrom, did you mean platform?",
                "reels.toml: unknown name Workers, did you mean workers?",
                "reels.toml: unknown name zzz, it can be platform, quality, workers, language, output",
            ),
        )
        self.assertEqual(found.values["platform"], Value("all", BUILT_IN))
        self.assertEqual(found.values["quality"], Value("draft", "set in reels.toml"))

    def test_secrets_are_refused_without_their_value(self) -> None:
        names = ("token", "webhook_token", "REELS_WEBHOOK_TOKEN", "password", "passwd", "api_key", "apiKey", "secret")
        texts = {name: f'{name} = "hunter2"' for name in names}
        texts["access_key"] = 'platform = "all"\n[service]\naccess_key = "hunter2"'
        texts["client_secret"] = 'services = [{ client_secret = "hunter2" }]'
        for name, text in texts.items():
            with self.subTest(name):
                place = "an environment variable, such as REELS_SERVICE_TOKEN"
                self.assert_refused(text, f"reels.toml: a secret does not belong here, move {name} to {place}")

    def test_names_that_only_look_similar_are_no_secrets(self) -> None:
        self.write("key = 1\nmonkey = 2")
        self.assertEqual(len(load().warnings), 2)
