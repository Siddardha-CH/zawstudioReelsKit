import contextlib
import tempfile
import unittest
from pathlib import Path

from reelskit.project.results import finished_film, project_name, results_folder
from support import touch

PROJECT = Path("work/projects/reel")


class ResultsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(contextlib.chdir(self.enterContext(tempfile.TemporaryDirectory())))
        PROJECT.mkdir(parents=True)

    def test_results_stay_in_the_project_without_a_setting(self) -> None:
        self.assertEqual(results_folder(PROJECT), PROJECT / "out")
        self.assertEqual(finished_film(PROJECT), PROJECT / "out" / "reel.mp4")

    def test_every_project_gets_its_own_folder_in_the_output(self) -> None:
        touch(Path("reels.toml"), b'output = "work/films"')
        self.assertEqual(finished_film(PROJECT), Path("work/films/reel/reel.mp4"))
        with contextlib.chdir(PROJECT):
            touch(Path("reels.toml"), b'output = "../../films"')
            self.assertEqual(project_name(Path()), "reel")
            self.assertEqual(results_folder(Path()), Path("../../films/reel"))

    def test_results_between_the_files_of_the_project_are_refused(self) -> None:
        for output in ("work/projects", "work/projects/reel", "work/projects/reel/films"):
            touch(Path("reels.toml"), f'output = "{output}"'.encode())
            with self.subTest(output), self.assertRaisesRegex(ValueError, "^reels.toml: output puts the results of .+"):
                results_folder(PROJECT)
