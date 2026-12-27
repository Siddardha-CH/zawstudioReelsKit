import tempfile
import unittest
from pathlib import Path

from reelskit.project.canvas import Canvas, Label, choose_font, text_width, wrap
from support import tiny_font, touch

WHITE, RED = "#FFFFFF", "#FF0010"


class CanvasTests(unittest.TestCase):
    def setUp(self) -> None:
        self.canvas = Canvas(40)
        self.canvas.add_space(20)

    def colored(self) -> set[tuple[int, int]]:
        points = ((x, y) for y in range(self.canvas.height) for x in range(self.canvas.width))
        return {point for point in points if self.canvas.color_at(*point) != WHITE}

    def test_space_is_added_below_the_picture(self) -> None:
        self.canvas.rectangle(0, 19, 1, 1, RED)
        self.assertEqual(self.canvas.add_space(5), 20)
        self.assertEqual(self.canvas.height, 25)
        self.assertEqual(self.colored(), {(0, 19)})

    def test_wide_and_tall_rectangles_fill_exactly_their_pixels(self) -> None:
        self.canvas.rectangle(3, 2, 6, 2, RED)
        self.canvas.rectangle(20, 5, 2, 9, RED)
        wide = {(x, y) for x in range(3, 9) for y in range(2, 4)}
        tall = {(x, y) for x in range(20, 22) for y in range(5, 14)}
        self.assertEqual(self.colored(), wide | tall)
        self.assertEqual(self.canvas.color_at(3, 2), RED)

    def test_part_outside_the_canvas_is_not_drawn(self) -> None:
        self.canvas.rectangle(-5, -5, 7, 6, RED)
        self.canvas.rectangle(38, 18, 9, 9, RED)
        self.canvas.rectangle(90, 0, 5, 5, RED)
        self.canvas.rectangle(5, 5, 0, 5, RED)
        self.assertEqual(self.colored(), {(0, 0), (1, 0), (38, 18), (39, 18), (38, 19), (39, 19)})

    def test_picture_is_copied_with_its_colors(self) -> None:
        green, blue, red = bytes(range(6)), bytes(range(10, 16)), bytes(range(20, 26))
        self.canvas.picture(5, 7, 3, green + blue + red)
        self.assertEqual(self.colored(), {(x, y) for x in range(5, 8) for y in range(7, 9)})
        self.assertEqual([self.canvas.color_at(*point) for point in ((5, 7), (7, 8))], ["#14000A", "#19050F"])

    def test_triangle_points_down(self) -> None:
        self.canvas.triangle(10, 3, 5, RED)
        widths = [sum((x, y) in self.colored() for x in range(40)) for y in range(3, 8)]
        self.assertEqual(widths, [5, 3, 3, 1, 1])
        self.assertIn((10, 7), self.colored())

    def test_dashes_have_gaps_and_end_in_time(self) -> None:
        self.canvas.dashes(2, 4, 15, RED)
        self.assertEqual({x for x, _ in self.colored()}, {*range(2, 9), *range(14, 17)})


class LabelTests(unittest.TestCase):
    def test_filter_reads_the_text_from_a_file_and_places_its_baseline(self) -> None:
        self.assertEqual(
            Label(80, 40, "50%: it's", 15, "#1F2328", 0.5).filter("3.txt"),
            "drawtext=fontfile=font:textfile=3.txt:expansion=none:fontsize=15:fontcolor=0x1F2328"
            ":x=80-text_w*0.5:y=40-ascent",
        )

    def test_width_depends_on_the_letters(self) -> None:
        self.assertLess(text_width("illi", 20), text_width("anna", 20))
        self.assertLess(text_width("anna", 20), text_width("ANNA", 20))
        self.assertEqual(text_width("日本", 20), 40)
        self.assertEqual(text_width("e\u0301", 20), text_width("e", 20))

    def test_text_breaks_at_spaces_and_the_rest_is_shortened(self) -> None:
        self.assertEqual(wrap("one two three", 66, 15, 2), ["one two", "three"])
        lines = wrap("one two three four five", 66, 15, 2)
        self.assertEqual(lines[0], "one two")
        self.assertRegex(lines[1], "^three.*…$")
        self.assertTrue(all(text_width(line, 15) <= 66 for line in lines))

    def test_long_word_is_shortened_and_no_text_has_no_lines(self) -> None:
        (line,) = wrap("a" * 100, 60, 15, 2)
        self.assertRegex(line, "^a+…$")
        self.assertEqual(wrap(" ", 60, 15, 2), [])


class FontTests(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_first_font_with_every_letter_is_chosen(self) -> None:
        touch(self.folder / "arial.ttf", tiny_font("abc"))
        full = touch(self.folder / "dejavu/DejaVuSans.ttf", tiny_font("abcł"))
        touch(self.folder / "NotoSans-Regular.ttf", tiny_font("abcłó"))
        self.assertEqual(choose_font(["ab", "ł"], [self.folder]), full)

    def test_font_with_the_fewest_missing_letters_is_the_next_choice(self) -> None:
        touch(self.folder / "arial.ttf", tiny_font("a"))
        better = touch(self.folder / "DejaVuSans.ttf", tiny_font("ab"))
        self.assertEqual(choose_font(["abc"], [self.folder]), better)

    def test_broken_and_missing_fonts_end_with_advice(self) -> None:
        touch(self.folder / "arial.ttf", b"no font")
        with self.assertRaisesRegex(FileNotFoundError, "install DejaVu Sans"):
            choose_font(["a"], [self.folder, self.folder / "missing"])


if __name__ == "__main__":
    unittest.main()
