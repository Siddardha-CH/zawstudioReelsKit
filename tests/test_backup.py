import tempfile
import unittest
from pathlib import Path
from unittest import mock

from reelskit.project.backup import back_up, replace_file, write_file


class BackupTests(unittest.TestCase):
    def setUp(self) -> None:
        self.file = Path(self.enterContext(tempfile.TemporaryDirectory())) / "data" / "napisy żółte.json"

    def names(self) -> list[str]:
        return sorted(file.name for file in self.file.parent.iterdir())

    def test_new_file_and_equal_content_need_no_copy(self) -> None:
        self.assertIsNone(write_file(self.file, b"one"))
        self.assertIsNone(write_file(self.file, b"one"))
        self.assertEqual(self.names(), [self.file.name])

    def test_other_content_is_kept_next_to_the_new_one(self) -> None:
        write_file(self.file, b"one")
        first, second = write_file(self.file, b"two"), write_file(self.file, b"three")
        assert first is not None and second is not None
        self.assertEqual((first.name, second.name), ("napisy żółte.backup-1.json", "napisy żółte.backup-2.json"))
        self.assertEqual([file.read_bytes() for file in (self.file, first, second)], [b"three", b"one", b"two"])

    def test_replacing_keeps_a_copy_of_equal_content_too(self) -> None:
        write_file(self.file, b"one")
        self.assertEqual(replace_file(self.file, b"one").read_bytes(), b"one")

    def test_number_follows_the_highest_one(self) -> None:
        write_file(self.file, b"one")
        self.file.with_name("napisy żółte.backup-7.json").write_bytes(b"old")
        self.assertEqual(back_up(self.file).name, "napisy żółte.backup-8.json")

    def test_file_that_another_program_holds_is_named(self) -> None:
        write_file(self.file, b"one")
        with (
            mock.patch("reelskit.project.backup.replacing", side_effect=PermissionError("busy")),
            self.assertRaisesRegex(PermissionError, "cannot save .+: close the program that has it open"),
        ):
            write_file(self.file, b"two")
        self.assertEqual((self.file.read_bytes(), self.names()), (b"one", [self.file.name]))


if __name__ == "__main__":
    unittest.main()
