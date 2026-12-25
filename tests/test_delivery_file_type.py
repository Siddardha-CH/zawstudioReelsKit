import tempfile
import unittest
from pathlib import Path

from reelskit.delivery.file_type import refuse_folder, require_type


class FileTypeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_the_file_type_counts_in_upper_and_lower_case(self) -> None:
        for name in ("film.mp4", "FILM.MP4", "a.b.Mp4", ".mp4"):
            with self.subTest(name=name):
                require_type(self.folder / name, ".mp4")

    def test_another_type_and_a_name_without_one_are_refused(self) -> None:
        for name in ("film.xyz", "film", "filmmp4", "film.mp4.part", "film."):
            with self.subTest(name=name), self.assertRaises(ValueError) as refused:
                require_type(self.folder / name, ".mp4")
            self.assertEqual(str(refused.exception), f"--out must end with .mp4, not '{name}'")

    def test_a_folder_is_refused_whatever_its_name_is(self) -> None:
        for name in ("films", "films.mp4"):
            folder = self.folder / name
            folder.mkdir()
            with self.subTest(name=name), self.assertRaises(ValueError) as refused:
                require_type(folder, ".mp4")
            message = f"cannot save to {folder}, it is a folder: give --out a file name that ends with .mp4"
            self.assertEqual(str(refused.exception), message)

    def test_the_folder_message_names_every_accepted_type(self) -> None:
        refuse_folder(self.folder / "cover.png", (".png", ".jpg"))
        with self.assertRaisesRegex(ValueError, r"ends with \.png, \.jpg$"):
            refuse_folder(self.folder, (".png", ".jpg"))


if __name__ == "__main__":
    unittest.main()
