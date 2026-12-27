import contextlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from reelskit.file_lock import lock
from reelskit.project import results_owner
from reelskit.project.results import claim_results, finished_film, results_folder, results_place
from reelskit.project.results_owner import OWNER_FILE, OtherProjectError
from support import link, touch

FIRST, SECOND = Path("shop/reel"), Path("school/reel")
FOLDER = Path("films/reel")


class OwnerCase(unittest.TestCase):
    def setUp(self) -> None:
        self.top = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(contextlib.chdir(self.top))
        touch(Path("reels.toml"), b"output = 'films'")
        for project in (FIRST, SECOND):
            touch(project / "data" / "film.json")

    def owner(self) -> str:
        name: str = json.loads((FOLDER / OWNER_FILE).read_text(encoding="utf-8"))["project"]
        return name


class OwnerTests(OwnerCase):
    def test_folder_belongs_to_the_project_that_used_it_first(self) -> None:
        self.assertEqual(claim_results(FIRST), FOLDER)
        self.assertEqual(claim_results(FIRST), FOLDER)
        self.assertEqual(finished_film(FIRST), FOLDER / "reel.mp4")
        names = "^the results folder films.reel belongs to .+shop.reel, not to .+school.reel: rename one"
        for use in (claim_results, results_folder, finished_film):
            with self.subTest(use.__name__), self.assertRaisesRegex(OtherProjectError, names):
                use(SECOND)
        self.assertEqual(results_place(SECOND), FOLDER)

    def test_results_in_the_project_get_no_file(self) -> None:
        touch(Path("reels.toml"), b"")
        self.assertEqual(claim_results(FIRST), FIRST / "out")
        self.assertFalse((FIRST / "out").exists())

    def test_reading_changes_nothing(self) -> None:
        self.assertEqual(results_folder(FIRST), FOLDER)
        self.assertFalse(FOLDER.exists())

    def test_folder_without_a_valid_note_is_free(self) -> None:
        film = touch(FOLDER / "reel.mp4")
        for note in (None, b"", b"{", b"[]", b'{"project": 1}', b'{"project": "\\u0000"}', b"\xff"):
            with self.subTest(note):
                if note is not None:
                    touch(FOLDER / OWNER_FILE, note)
                self.assertEqual(finished_film(SECOND), FOLDER / "reel.mp4")
                claim_results(SECOND)
                self.assertEqual(self.owner(), "../../school/reel")
        self.assertTrue(film.is_file())

    def test_folder_of_a_project_that_is_gone_is_free(self) -> None:
        claim_results(FIRST)
        FIRST.rename("shop/renamed")
        touch(FIRST / ".cache" / "left.png")
        self.assertEqual(results_folder(SECOND), FOLDER)
        claim_results(SECOND)
        self.assertEqual(self.owner(), "../../school/reel")

    def test_one_project_can_have_several_paths(self) -> None:
        claim_results(FIRST)
        link(Path("linked/reel"), FIRST)
        names = [self.top / FIRST, Path("linked/reel"), Path("shop/../shop/reel")]
        if Path("SHOP").exists():
            names += [Path("SHOP/REEL"), Path("Shop/Reel")]
        for name in names:
            with self.subTest(name):
                self.assertTrue(claim_results(name).samefile(FOLDER))
        self.assertEqual(self.owner(), "../../shop/reel")

    def test_copy_of_the_folder_where_reels_runs_has_its_own_results(self) -> None:
        claim_results(FIRST)
        copy = Path("copy")
        touch(copy / "reels.toml", b"output = 'films'")
        touch(copy / FIRST / "data" / "film.json")
        touch(copy / FOLDER / OWNER_FILE, (FOLDER / OWNER_FILE).read_bytes())
        with contextlib.chdir(copy):
            self.assertEqual(claim_results(FIRST), FOLDER)

    def test_output_elsewhere_names_the_whole_path(self) -> None:
        with contextlib.chdir("shop"):
            touch(Path("reels.toml"), b"output = '../films'")
            claim_results(Path("reel"))
        self.assertEqual(self.owner(), (self.top / FIRST).as_posix())


class SameMomentTests(OwnerCase):
    def test_second_command_waits_and_sees_the_first_one(self) -> None:
        note = touch(FOLDER / OWNER_FILE, b"").open("ab")
        lock(note.fileno())

        def first_is_ready(_: float) -> None:
            note.write(b'{"project": "../../shop/reel"}')
            note.close()

        with mock.patch("time.sleep", side_effect=first_is_ready) as sleep, self.assertRaises(OtherProjectError):
            claim_results(SECOND)
        sleep.assert_called_once()

    def test_disk_without_locks_is_used_anyway(self) -> None:
        no_locks = mock.patch.object(results_owner, "lock", side_effect=OSError)
        with no_locks, mock.patch("time.sleep") as sleep:
            claim_results(FIRST)
        self.assertEqual(sleep.call_count, results_owner.LOCK_ATTEMPTS)
        self.assertEqual(self.owner(), "../../shop/reel")


if __name__ == "__main__":
    unittest.main()
