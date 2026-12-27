import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from reelskit.cli.app import main
from reelskit.shell import quoted


class QuotedTests(unittest.TestCase):
    def test_only_a_path_that_a_shell_would_split_gets_quotes(self) -> None:
        for path in ("work/projects/my-film", "C:\\films\\żółw_2", "../film.mp4", "~/reels"):
            with self.subTest(path):
                self.assertEqual(quoted(path), path)
        for path in ("work/my film", "a&b", "film (2)", "it's"):
            with self.subTest(path):
                self.assertEqual(quoted(path), f'"{path}"')

    def test_commands_in_messages_can_be_copied(self) -> None:
        self.enterContext(contextlib.chdir(self.enterContext(tempfile.TemporaryDirectory())))
        Path("my film", "data").mkdir(parents=True)
        for command, advice in (
            (["loop", "my film"], '`reels render "my film"`'),
            (["review", "my film"], '`reels render "my film"`'),
            (["notes", "my film"], '`reels notes "my film" FILE`'),
            (["captions", "my film"], 'reels captions "my film" <file>'),
        ):
            with self.subTest(command), contextlib.redirect_stderr(io.StringIO()) as errors:
                self.assertEqual(main(command), 2)
                self.assertIn(advice, errors.getvalue())


if __name__ == "__main__":
    unittest.main()
