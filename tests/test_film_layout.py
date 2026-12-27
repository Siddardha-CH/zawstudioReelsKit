import unittest
from dataclasses import replace
from itertools import product

from reelskit.delivery.profiles import PLATFORMS, SIZES
from reelskit.film.layout import Area, TextBlock, place_problem, placed
from reelskit.project.margins import Element, covered
from reelskit.standards import LAYOUT_SIZE


class TextBlockTests(unittest.TestCase):
    def test_wrong_values_name_the_choices(self) -> None:
        for changes, message in (
            ({"text": " \n"}, "text cannot be empty"),
            ({"align": "centre"}, "unknown align 'centre', use one of: left, center, right"),
            ({"place": "bottom"}, "unknown place 'bottom', use one of: top, middle, lower-third"),
            ({"place": "top", "y": 860}, "place and y both set the height of the text, use only one of them"),
            ({"line_height": 0.79}, "line_height is 0.79, it must be from 0.8 to 3"),
            ({"line_height": 3.01}, "line_height is 3.01, it must be from 0.8 to 3"),
        ):
            with self.subTest(message), self.assertRaises(ValueError) as caught:
                replace(TextBlock(text="A"), **changes)
            self.assertEqual(str(caught.exception), message)

    def test_line_height_moves_every_line_but_the_first(self) -> None:
        for line_height, tops, height in (
            (0.8, [500, 580, 660], 280),
            (1.2, [500, 620, 740], 360),
            (3, [500, 800, 1100], 720),
        ):
            with self.subTest(line_height):
                block = TextBlock(text="A\nB\nC", size=100, y=500, line_height=line_height)
                self.assertEqual((block.line_tops, block.height), (tops, height))
                self.assertEqual(replace(block, text="A").height, 120)

    def test_text_without_a_position_starts_at_860(self) -> None:
        self.assertEqual(TextBlock(text="A\nB", size=100).line_tops, [860, 980])


class AlignmentTests(unittest.TestCase):
    def test_edges_stay_on_the_safe_margin_whatever_the_width(self) -> None:
        for width in (10, 400, 820):
            with self.subTest(width=width):
                lefts = {align: TextBlock(text="A", align=align).left(width) for align in ("left", "center", "right")}
                self.assertEqual(lefts, {"left": 130, "center": (1080 - width) / 2, "right": 950 - width})

    def test_drawing_uses_the_same_edges_in_every_size(self) -> None:
        for size, margin in ((SIZES["720p"], 87), (SIZES["1080p"], 130), (SIZES["4k"], 260)):
            for align, expression in (
                ("left", f"{margin}"),
                ("center", "(w-text_w)/2"),
                ("right", f"w-text_w-{margin}"),
            ):
                with self.subTest(size=size.name, align=align):
                    self.assertEqual(TextBlock(text="A", align=align).drawn_left((size.width, size.height)), expression)

    def test_area_of_a_line_follows_its_own_width(self) -> None:
        block = TextBlock(text="Long line\n\nShort", size=100, y=500, align="right")
        self.assertEqual(block.areas([400, 0, 200]), [Area(550, 500, 400, 100), Area(750, 740, 200, 100)])

    def test_areas_meet_only_when_they_share_pixels(self) -> None:
        area = Area(130, 500, 200, 100)
        for left, top, expected in (
            (130, 500, True),
            (329, 599, True),
            (-69, 401, True),
            (330, 500, False),
            (-70, 500, False),
            (130, 600, False),
            (130, 400, False),
        ):
            with self.subTest(left=left, top=top):
                other = Area(left, top, 200, 100)
                self.assertEqual((area.meets(other), other.meets(area)), (expected, expected))


class PlaceTests(unittest.TestCase):
    def test_no_place_is_under_the_interface_of_any_platform(self) -> None:
        for platform, place, lines, size in product(
            PLATFORMS.values(), ("top", "middle", "lower-third"), (1, 2, 7), (16, 95)
        ):
            with self.subTest(platform=platform.name, place=place, lines=lines, size=size):
                block = placed(TextBlock(text="\n".join("A" * lines), size=size, place=place), platform)
                element = Element(place, 130, 820, block.top, block.height)
                self.assertEqual(covered([element], platform), [])

    def test_places_are_the_edges_and_the_middle_of_the_uncovered_part(self) -> None:
        block = TextBlock(text="A\nB", size=100)
        for name, top, bottom in (("all", 288, 1248), ("tiktok", 240, 1260)):
            tops = [
                placed(replace(block, place=place), PLATFORMS[name]).top for place in ("top", "middle", "lower-third")
            ]
            with self.subTest(platform=name):
                self.assertEqual(tops, [top, (top + bottom - block.height) / 2, bottom - block.height])

    def test_text_without_a_place_stays_where_it_is(self) -> None:
        for block in (TextBlock(text="A"), TextBlock(text="A", y=1700)):
            self.assertIs(placed(block, PLATFORMS["all"]), block)
            self.assertIsNone(place_problem(block, PLATFORMS["all"]))

    def test_text_higher_than_the_uncovered_part_is_refused(self) -> None:
        zones = PLATFORMS["all"].zones
        self.assertEqual(LAYOUT_SIZE[1] - zones.top - zones.bottom, 960)
        block = TextBlock(text="\n".join("A" * 8), size=100, place="middle")
        self.assertIsNone(place_problem(block, PLATFORMS["all"]))
        advice = "use fewer lines, a smaller size or y instead of place"
        for name, size, message in (
            ("all", 101, f"the text is 970 px high, but the apps leave only 960 px uncovered, {advice}"),
            ("tiktok", 107, f"the text is 1027 px high, but tiktok leaves only 1020 px uncovered, {advice}"),
        ):
            with self.subTest(platform=name):
                self.assertEqual(place_problem(replace(block, size=size), PLATFORMS[name]), message)


if __name__ == "__main__":
    unittest.main()
