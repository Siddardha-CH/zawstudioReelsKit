import contextlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from reelskit.project import finished_films
from reelskit.project.assets import sha256_file
from reelskit.project.finished_films import RECORD, Finished
from support import touch


class FinishedFilmsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_saved_films_are_read_again(self) -> None:
        films = {"żółw.mp4": Finished("a", "b", 3.5, True), "b.mp4": Finished("c", "d", None, False)}
        finished_films.save(self.folder, Path("offers.csv"), films)
        self.assertEqual(finished_films.load(self.folder), films)

    def test_missing_or_damaged_record_counts_as_no_films(self) -> None:
        self.assertEqual(finished_films.load(self.folder), {})
        films = (b"[]", b'{"a.mp4": 1}', b'{"a.mp4": {"made_from": "a"}}')
        for content in (b"{", b"[]", b"{}", b"\xff", *(b'{"table": 5, "films": ' + part + b"}" for part in films)):
            with self.subTest(content):
                touch(self.folder / RECORD, content)
                self.assertEqual(finished_films.load(self.folder), {})
                finished_films.refuse_other_table(self.folder, Path("offers.csv"))

    def test_folder_belongs_to_a_table_that_still_exists(self) -> None:
        first, second = (touch(self.folder / month / "offers.csv") for month in ("jan", "feb"))
        films = self.folder / "films"
        finished_films.save(films, first, {})
        finished_films.refuse_other_table(films, self.folder / "feb" / ".." / "jan" / "offers.csv")
        with self.assertRaisesRegex(ValueError, "holds the films of .+jan.+, not of .+feb.+ Rename one of"):
            finished_films.refuse_other_table(films, second)
        first.rename(self.folder / "jan" / "old.csv")
        finished_films.refuse_other_table(films, second)

    def test_moved_run_folder_takes_its_tables_along(self) -> None:
        old, new = self.folder / "old", self.folder / "new"
        table = touch(old / "offers.csv")
        with contextlib.chdir(old):
            finished_films.save(old / "films", table, {})
        self.assertEqual(json.loads((old / "films" / RECORD).read_text(encoding="utf-8"))["table"], "../offers.csv")
        shutil.copytree(old, new)
        finished_films.refuse_other_table(new / "films", new / "offers.csv")
        with self.assertRaises(ValueError):
            finished_films.refuse_other_table(new / "films", table)

    def test_only_the_same_film_from_the_same_sources_is_current(self) -> None:
        film = touch(self.folder / "a.mp4")
        record = Finished("sources", sha256_file(film), 3, True)
        self.assertTrue(finished_films.is_current(film, record, "sources"))
        self.assertFalse(finished_films.is_current(film, record, "other"))
        self.assertFalse(finished_films.is_current(film, None, "sources"))
        touch(film, b"y")
        self.assertFalse(finished_films.is_current(film, record, "sources"))
        film.unlink()
        self.assertFalse(finished_films.is_current(film, record, "sources"))


class SumTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_moved_folder_keeps_the_sums(self) -> None:
        first, second = (touch(self.root / name / "film" / "a.js") for name in ("first", "second"))
        sums = finished_films.sums([first], self.root / "first")
        self.assertEqual(list(sums), ["film/a.js"])
        self.assertEqual(finished_films.sums([second], self.root / "second"), sums)

    def test_letter_case_does_not_count_where_the_system_ignores_it(self) -> None:
        file = touch(self.root / "a.js")
        with mock.patch("os.path.normcase", str.lower):
            sums = [finished_films.sums([self.root / name], self.root) for name in ("a.js", "A.js")]
        self.assertEqual([list(names) for names in sums], [["a.js"], ["a.js"]])
        self.assertTrue(file.is_file())

    def test_changed_file_has_another_sum(self) -> None:
        file = touch(self.root / "a.js")
        before = finished_films.sums([file], self.root)
        self.assertEqual(finished_films.sums([file], self.root), before)
        touch(file, b"longer")
        self.assertNotEqual(finished_films.sums([file], self.root), before)

    def test_large_file_is_read_once(self) -> None:
        file = touch(self.root / "clip.mp4")
        with mock.patch.object(finished_films, "sha256_file", return_value="sum") as read:
            for _ in range(3):
                finished_films.sums([file, file], self.root)
        read.assert_called_once()

    def test_file_that_cannot_be_read_never_counts_as_the_same(self) -> None:
        file = self.root / "none.js"
        self.assertNotEqual(finished_films.sums([file], self.root), finished_films.sums([file], self.root))

    def test_facts_decide_together_and_in_any_order_of_their_names(self) -> None:
        self.assertEqual(finished_films.made_from({"a": 1, "b": 2}), finished_films.made_from({"b": 2, "a": 1}))
        self.assertNotEqual(finished_films.made_from({"a": 1}), finished_films.made_from({"a": "1"}))


if __name__ == "__main__":
    unittest.main()
