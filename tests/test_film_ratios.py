import unittest
from typing import Any

from reelskit.delivery.profiles import PLATFORMS, RATIOS, Ratio
from reelskit.film.layout import free_height
from reelskit.film.spec import Captions, FilmSpec, Scene
from reelskit.schema import SpecError
from support import FONT, film_spec, scene

EVERYWHERE = PLATFORMS["all"]
WIDE, SQUARE, PORTRAIT = RATIOS["16:9"], RATIOS["1:1"], RATIOS["4:5"]


def film(ratio: Ratio, *scenes: dict[str, Any], **changes: Any) -> FilmSpec:
    data = {"duration_s": 4, "size": [1080, 1920], "background": "#000000", "font": FONT, "scenes": list(scenes)}
    return FilmSpec.from_dict(data | changes, EVERYWHERE, ratio)


def box(x: int, y: int, w: int, h: int) -> dict[str, Any]:
    return {"x": x, "y": y, "w": w, "h": h, "color": "#FFFFFF"}


def drawn(ratio: Ratio, **changes: Any) -> Scene:
    return film(ratio, scene(**changes)).scenes[0]


def free_share(block: Any, ratio: Ratio) -> float:
    """Return how much of the uncovered height that is left stands above a text."""
    return float((block.top - EVERYWHERE.zones_for(ratio).top) / (free_height(EVERYWHERE, ratio) - block.height))


class AutomaticPositionTests(unittest.TestCase):
    def test_vertical_film_keeps_every_written_value(self) -> None:
        written = film_spec()
        self.assertEqual([item.top for item in written.scenes], [800, 900])
        self.assertEqual((written.size, written.ratio.name), ((1080, 1920), "9:16"))

    def test_text_keeps_its_size_and_its_share_of_the_free_height(self) -> None:
        for y in (288, 640, 1104):
            for ratio in (PORTRAIT, SQUARE, WIDE):
                with self.subTest(y=y, ratio=ratio.name):
                    text = drawn(ratio, size=120, y=y)
                    self.assertEqual(text.size, 120)
                    self.assertAlmostEqual(free_share(text, ratio), (y - 288) / (960 - 144), delta=0.001)

    def test_text_over_a_covered_zone_moves_into_the_free_part(self) -> None:
        for y, share in ((100, 0), (1800, 1)):
            with self.subTest(y=y):
                self.assertEqual(free_share(drawn(WIDE, y=y), WIDE), share)

    def test_named_place_belongs_to_the_shape(self) -> None:
        for place, share in (("top", 0), ("middle", 0.5), ("lower-third", 1)):
            with self.subTest(place):
                self.assertAlmostEqual(free_share(drawn(SQUARE, place=place), SQUARE), share, delta=0.001)

    def test_parts_of_a_scene_move_together(self) -> None:
        texts = [{"text": "One", "y": 500, "size": 90}, {"text": "Two", "y": 700, "size": 60}]
        parts = {"boxes": [box(420, 640, 240, 8)], "logo": {"x": 440, "y": 380, "w": 200}}
        moved = drawn(WIDE, text="", texts=texts, **parts)
        one, two = moved.texts
        assert moved.logo is not None
        self.assertEqual((two.top - one.top, moved.boxes[0].y - one.top, one.top - moved.logo.y), (200, 140, 120))
        self.assertEqual((moved.boxes[0].x, moved.boxes[0].w, moved.logo.x), (840, 240, 860))

    def test_side_of_a_scene_follows_the_side_of_its_text(self) -> None:
        for align, x in (("left", 130), ("center", 550), ("right", 970)):
            with self.subTest(align):
                moved = drawn(WIDE, align=align, boxes=[box(130, 800, 200, 8)])
                self.assertEqual(moved.boxes[0].x, x)

    def test_box_at_an_edge_of_the_frame_stays_there(self) -> None:
        for written, expected in (
            ((0, 0, 1080, 1920), (0, 0, 1920, 1080)),
            ((0, 1700, 1080, 220), (0, 860, 1920, 220)),
            ((0, 0, 40, 1920), (0, 0, 40, 1080)),
            ((1040, 0, 40, 1920), (1880, 0, 40, 1080)),
        ):
            with self.subTest(written):
                moved = drawn(WIDE, boxes=[box(*written)]).boxes[0]
                self.assertEqual((moved.x, moved.y, moved.w, moved.h), expected)

    def test_captions_keep_their_share_as_a_text_of_two_lines(self) -> None:
        captions = film(WIDE, scene(), captions={"file": "captions.json", "y": 1248 - 144, "size": 60}).captions
        assert captions is not None
        self.assertEqual((captions.y, captions.size), (WIDE.height - 130 - 144, 60))

    def test_film_can_be_written_in_another_shape(self) -> None:
        wide = film(WIDE, scene(y=400), size=[1920, 1080])
        self.assertEqual((wide.size, wide.scenes[0].top), ((1920, 1080), 400))
        vertical = film(RATIOS["9:16"], scene(y=130), size=[1920, 1080])
        self.assertEqual((vertical.size, vertical.scenes[0].top), ((1080, 1920), 288))


class OwnPositionTests(unittest.TestCase):
    def test_position_in_ratios_wins_only_in_its_shape(self) -> None:
        text = {"y": 640, "align": "left", "ratios": {"16:9": {"y": 380, "size": 90, "align": "center"}}}
        wide, square = drawn(WIDE, **text), drawn(SQUARE, **text)
        self.assertEqual((wide.top, wide.size, wide.align), (380, 90, "center"))
        self.assertEqual((square.size, square.align), (96, "left"))
        self.assertEqual(drawn(RATIOS["9:16"], **text).top, 640)

    def test_position_can_be_set_for_the_shape_of_the_file(self) -> None:
        self.assertEqual(drawn(RATIOS["9:16"], y=640, ratios={"9:16": {"y": 700}}).top, 700)

    def test_new_place_replaces_y_and_the_other_way(self) -> None:
        self.assertEqual(drawn(WIDE, y=640, ratios={"16:9": {"place": "top"}}).top, 130)
        self.assertEqual(drawn(WIDE, place="top", ratios={"16:9": {"y": 500}}).top, 500)

    def test_new_y_takes_the_other_parts_along(self) -> None:
        moved = drawn(WIDE, y=800, ratios={"16:9": {"y": 400}}, boxes=[box(400, 940, 280, 6)])
        self.assertEqual((moved.top, moved.boxes[0].y), (400, 540))

    def test_parts_keep_their_distance_to_a_text_with_a_place(self) -> None:
        vertical = RATIOS["9:16"]
        for name, text in (
            ("new y, near line", {"place": "top", "ratios": {"16:9": {"y": 200}}, "boxes": [box(400, 420, 280, 8)]}),
            ("new y, far line", {"place": "top", "ratios": {"16:9": {"y": 200}}, "boxes": [box(400, 900, 280, 8)]}),
            ("new place", {"y": 300, "ratios": {"16:9": {"place": "middle"}}, "boxes": [box(400, 440, 280, 8)]}),
            ("other place", {"place": "top", "ratios": {"16:9": {"place": "middle"}}, "boxes": [box(9, 440, 9, 8)]}),
        ):
            with self.subTest(name):
                parts = text | {"logo": {"x": 440, "y": 500, "w": 200}}
                written, moved = drawn(vertical, **parts), drawn(WIDE, **parts)
                assert written.logo is not None and moved.logo is not None
                self.assertEqual(moved.boxes[0].y - moved.top, written.boxes[0].y - written.top)
                self.assertEqual(moved.logo.y - moved.top, written.logo.y - written.top)

    def test_text_without_a_place_takes_its_line_along_as_written(self) -> None:
        line = [box(400, 440, 280, 8)]
        for own, expected in (({}, (140, 280)), ({"16:9": {"y": 200}}, (200, 340)), ({"1:1": {"y": 200}}, (140, 280))):
            with self.subTest(own):
                moved = drawn(WIDE, y=300, ratios=own, boxes=line)
                self.assertEqual((moved.top, moved.boxes[0].y), expected)

    def test_boxes_and_logo_of_a_shape_are_used_as_written(self) -> None:
        own = {"boxes": [box(5, 6, 7, 8)], "logo": {"x": 200, "y": 150, "w": 300}}
        parts = {"boxes": [box(0, 900, 90, 90)] * 2, "logo": {"x": 440, "y": 300, "w": 200}}
        moved = drawn(WIDE, **parts, ratios={"16:9": own})
        assert moved.logo is not None
        self.assertEqual([(item.x, item.y, item.w, item.h) for item in moved.boxes], [(5, 6, 7, 8)])
        self.assertEqual((moved.logo.x, moved.logo.y, moved.logo.w), (200, 150, 300))
        self.assertEqual(len(drawn(SQUARE, **parts, ratios={"16:9": own}).boxes), 2)
        self.assertEqual(drawn(WIDE, **parts, ratios={"16:9": {"boxes": []}}).boxes, ())

    def test_each_of_several_texts_has_its_own_position(self) -> None:
        texts = [{"text": "One", "y": 500, "ratios": {"1:1": {"y": 200}}}, {"text": "Two", "y": 700}]
        one, two = drawn(SQUARE, text="", texts=texts).texts
        self.assertEqual((one.top, two.top), (200, 400))

    def test_captions_have_their_own_position(self) -> None:
        captions = {"file": "captions.json", "y": 1100, "ratios": {"1:1": {"y": 700, "size": 44}}}
        square = film(SQUARE, scene(), captions=captions).captions
        assert isinstance(square, Captions)
        self.assertEqual((square.y, square.size), (700, 44))


class ProblemTests(unittest.TestCase):
    def refused(self, ratio: Ratio, *scenes: dict[str, Any], **changes: Any) -> str:
        with self.assertRaises(SpecError) as error:
            film(ratio, *scenes, **changes)
        return "\n".join(error.exception.problems)

    def test_wrong_values_are_named_in_every_shape(self) -> None:
        for ratios, message in (
            ({"3:4": {"y": 1}}, "unknown ratio '3:4' in ratios, use one of: 9:16, 4:5, 1:1, 16:9"),
            ({"16:9": {"align": "up"}}, "ratios 16:9: unknown align 'up', use one of: left, center, right"),
            ({"16:9": {"y": "low"}}, "ratios 16:9: y must be a whole number"),
            ({"16:9": {"z": 1}}, "ratios 16:9: unknown fields: z"),
            ({"1:1": {"boxes": [{"x": 1}]}}, "ratios 1:1: boxes item 1: missing fields: color, h, w, y"),
        ):
            for ratio in RATIOS.values():
                with self.subTest(ratios, ratio=ratio.name):
                    self.assertIn(message, self.refused(ratio, scene(ratios=ratios)))

    def test_captions_refuse_an_unknown_shape(self) -> None:
        captions = {"file": "captions.json", "ratios": {"wide": {"y": 1}}}
        self.assertIn("captions: unknown ratio 'wide' in ratios", self.refused(WIDE, scene(), captions=captions))

    def test_scene_that_is_too_high_for_a_shape_names_the_way_out(self) -> None:
        texts = [{"text": "One", "y": 300}, {"text": "Two", "y": 1150}]
        self.assertEqual(
            self.refused(SQUARE, scene(), scene(text="", texts=texts)),
            "film.json: scene 2: its texts and boxes are 965 px high together, but the apps leave only 698 px"
            " uncovered, set their positions for 1:1 in ratios",
        )
        own = [text | {"ratios": {"1:1": {"y": y}}} for text, y in zip(texts, (200, 600), strict=True)]
        self.assertEqual([text.top for text in drawn(SQUARE, text="", texts=own).texts], [200, 600])

    def test_new_place_of_one_text_leaves_the_others_too_high(self) -> None:
        texts = [{"text": "One", "y": 300, "ratios": {"1:1": {"place": "middle"}}}]
        texts += [{"text": "Two", "y": 320}, {"text": "Three", "y": 1150}]
        self.assertIn("are 945 px high together", self.refused(SQUARE, scene(text="", texts=texts)))

    def test_composition_stays_in_its_shape(self) -> None:
        data = {"composition": "film/index.html", "provider": "hyperframes", "duration_s": 3, "size": [1920, 1080]}
        self.assertEqual(FilmSpec.from_dict(data, EVERYWHERE, WIDE).size, (1920, 1080))
        with self.assertRaises(SpecError) as error:
            FilmSpec.from_dict(data, EVERYWHERE, SQUARE)
        self.assertEqual(
            error.exception.problems,
            [
                'film.json: the composition is a 16:9 page and cannot change its shape: "format" in reel.json has to be'
                ' "16:9" too, and 1:1 needs a film of its own with an HTML file, size [1080, 1080] and "format": "1:1"'
            ],
        )


if __name__ == "__main__":
    unittest.main()
