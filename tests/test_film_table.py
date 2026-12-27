import tempfile
import unittest
from pathlib import Path

from reelskit.project import film_table
from reelskit.project.film_table import Row, Table
from reelskit.project.params import choose, describe
from reelskit.schema import SpecError
from support import touch

FILM = {
    "params": {
        "name": {"type": "text", "default": "Jacket"},
        "price": {"type": "number", "default": 39},
        "count": {"type": "integer", "default": 1},
        "is_new": {"type": "boolean", "default": False},
    }
}
RULES = describe(FILM, "film.json")


class TableTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "offers.csv"

    def read(self, text: str, encoding: str = "utf-8") -> Table:
        return film_table.read(touch(self.path, text.encode(encoding)))

    def problems(self, text: str, encoding: str = "utf-8") -> list[str]:
        with self.assertRaises(SpecError) as caught:
            self.read(text, encoding)
        return caught.exception.problems


class ReadTests(TableTestCase):
    def test_rows_have_the_numbers_that_a_spreadsheet_shows(self) -> None:
        table = self.read('name,price\r\n"Coat,\r\nwarm",49\r\n\r\n , \r\n Hat ,9\r\n')
        rows = (Row(2, {"name": "Coat,\nwarm", "price": "49"}), Row(5, {"name": "Hat", "price": "9"}))
        self.assertEqual((table.columns, table.rows, table.problems), (("name", "price"), rows, ()))

    def test_every_usual_separator_and_the_mark_of_a_spreadsheet_are_read(self) -> None:
        for separator in ",;\t":
            for encoding in ("utf-8", "utf-8-sig"):
                with self.subTest(separator=separator, encoding=encoding):
                    table = self.read(f"name{separator}price\nŻółw{separator}49\n", encoding)
                    self.assertEqual(table.separator, separator)
                    self.assertEqual(table.rows, (Row(2, {"name": "Żółw", "price": "49"}),))

    def test_first_line_can_name_the_separator(self) -> None:
        for line in ("sep=;", '"sep=;"', "SEP=;"):
            with self.subTest(line):
                table = self.read(f"{line}\r\nname;price\r\na,b;49,90\r\n", "utf-8-sig")
                self.assertEqual((table.separator, table.columns), (";", ("name", "price")))
                self.assertEqual(table.rows, (Row(2, {"name": "a,b", "price": "49,90"}),))
        self.assertEqual(self.read("sep=\t\nname\nHat\n").separator, "\t")
        self.assertEqual(self.read("sep=,b\n1,2\n").columns, ("sep=", "b"))
        message = "offers.csv: line 4: wrong quotation marks, unexpected end of data"
        self.assertEqual(self.problems('sep=;\nname\n"Hat\nCoat\n'), [message])

    def test_table_with_one_column_needs_no_separator(self) -> None:
        self.assertEqual(self.read("price\n49\n").rows, (Row(2, {"price": "49"}),))

    def test_empty_cells_after_the_last_column_do_not_count(self) -> None:
        self.assertEqual(self.read("name,price,,\nHat,,,\n").rows, (Row(2, {"name": "Hat", "price": ""}),))

    def test_rows_with_too_few_or_too_many_cells_do_not_hide_the_good_ones(self) -> None:
        table = self.read("name,price\nHat\nCoat,49\nScarf,49,90\n")
        self.assertEqual([row.number for row in table.rows], [3])
        advice = "Write a text that holds the separator in quotation marks"
        self.assertEqual(
            table.problems,
            (
                (2, "offers.csv, row 2: needs 2 cells like row 1, not 1"),
                (4, f"offers.csv, row 4: needs 2 cells like row 1, not 3. {advice}"),
            ),
        )

    def test_table_that_cannot_be_read_says_why(self) -> None:
        for text, problems in (
            ("", ["offers.csv, row 1: names no columns, write the names of the parameters there"]),
            ("\nname\nHat\n", ["offers.csv, row 1: names no columns, write the names of the parameters there"]),
            ("name\n\n", ["offers.csv: has no rows below the names of the columns"]),
            (
                "name,,price,price\nHat,1,2,3\n",
                [
                    "offers.csv, row 1: column 2 has no name",
                    "offers.csv, row 1, column price: is there more than once",
                ],
            ),
            ('name\n"Hat\nCoat\n', ["offers.csv: line 3: wrong quotation marks, unexpected end of data"]),
        ):
            with self.subTest(text=text):
                self.assertEqual(self.problems(text), problems)

    def test_other_encoding_is_refused_and_not_guessed(self) -> None:
        advice = "save it again as CSV with the UTF-8 encoding"
        self.assertEqual(self.problems("name\nŻółw\n", "cp1250"), [f"offers.csv: is not saved as UTF-8, {advice}"])


class ValueTests(TableTestCase):
    def values(self, text: str) -> dict[str, object]:
        table = self.read(text)
        return dict(choose(FILM, "film.json", table.given(table.rows[0], RULES)).values)

    def test_cells_become_values_of_the_type_of_the_parameter(self) -> None:
        found = self.values("name,price,count,is_new,file\n49,49.90,3,true,a\n")
        self.assertEqual(found, {"name": "49", "price": 49.9, "count": 3, "is_new": True})

    def test_missing_column_is_the_default_and_an_empty_cell_is_an_empty_text(self) -> None:
        self.assertEqual(self.values("name,price\n,49\n"), {"name": "", "price": 49, "count": 1, "is_new": False})

    def test_decimal_comma_between_tabs_is_read_when_it_cannot_mean_thousands(self) -> None:
        for text, price in (("49,90", 49.9), ("-0,5", -0.5), ("1,2345", 1.2345)):
            self.assertEqual(self.values(f"name\tprice\n1,5\t{text}\n"), self.values(f"name\tprice\n1,5\t{price}\n"))
        with self.assertRaisesRegex(SpecError, "price: must be a number such as 49 or 49.99, not '1,234'"):
            self.values("name\tprice\na\t1,234\n")

    def test_polish_spreadsheet_writes_booleans_in_its_language(self) -> None:
        for text, value in (("PRAWDA", True), ("FAŁSZ", False), ("fałsz", False), ("TRUE", True)):
            found = self.values(f"is_new;name\n{text};{text}\n")
            self.assertEqual((found["is_new"], found["name"]), (value, text))
        with self.assertRaisesRegex(SpecError, "is_new: must be true or false, not 'tak'"):
            self.values("is_new;name\ntak;a\n")

    def test_decimal_comma_is_read_only_beside_semicolons(self) -> None:
        self.assertEqual(self.values("price;name\n49,90;1,5\n"), self.values("price;name\n49.90;1,5\n"))
        self.assertEqual(self.values("price;name\n-0,5;1,5\n")["price"], -0.5)
        for text in ('price\n"49,90"\n', "price;name\n1,234,5;a\n"):
            with self.subTest(text=text), self.assertRaisesRegex(SpecError, "offers.csv, row 2, column price: must be"):
                self.values(text)

    def test_numbers_are_written_as_the_table_does(self) -> None:
        self.assertEqual(self.read("name;price\na;1\n").decimal(3.5), "3,5")
        self.assertEqual(self.read("name,price\na,1\n").decimal(3.5), "3.5")


class NameTests(TableTestCase):
    def names(self, *cells: str) -> list[str]:
        table = self.read("file\n" + "".join(f"{cell}\n" for cell in cells))
        return [table.film_name(row, "file") for row in table.rows]

    def test_names_are_safe_on_every_system(self) -> None:
        self.assertEqual(
            self.names("Winter Jacket.MP4", "../Żółty płaszcz", "a/b"), ["winter-jacket", "żółty-płaszcz", "a-b"]
        )
        self.assertLess(len(self.names("a" * 300)[0]), 100)

    def test_cell_without_a_usable_name_is_explained(self) -> None:
        for cell, message in (
            ("..", "must have a letter or digit for the name of a film, not '..'"),
            (".mp4", "must have a letter or digit for the name of a film, not '.mp4'"),
            ("NUL", "'NUL' cannot be the name of a film, Windows keeps it for a device"),
        ):
            with self.subTest(cell), self.assertRaises(SpecError) as caught:
                self.names(cell)
            self.assertEqual(caught.exception.problems, [f"offers.csv, row 2, column file: {message}"])

    def test_column_for_the_names(self) -> None:
        table = self.read("file,name,Prise\na,b,1\n")
        self.assertEqual(table.name_column(None, RULES), "file")
        self.assertEqual(table.name_column("name", RULES), "name")
        self.assertIsNone(table.name_column(None, {**RULES, "file": RULES["name"]}))
        self.assertIsNone(self.read("name\nb\n").name_column(None, RULES))
        with self.assertRaisesRegex(
            SpecError, "offers.csv: there is no column 'product', use one of: file, name, Prise"
        ):
            table.name_column("product", RULES)

    def test_column_that_no_parameter_uses_is_a_mistake(self) -> None:
        table = self.read("file,name,Prise\na,b,1\n")
        advice = "offers.csv, row 1, column Prise: there is no parameter 'Prise', did you mean price?"
        self.assertEqual(table.unknown_columns(RULES, "file"), [(1, advice)])
        self.assertEqual(len(table.unknown_columns(RULES, None)), 2)


if __name__ == "__main__":
    unittest.main()
