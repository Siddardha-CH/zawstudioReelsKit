import tempfile
import unittest
from pathlib import Path
from typing import Any

from reelskit.film.clip_fill import Fill, background, blur_size, on_background, with_project_colors
from reelskit.film.spec import FilmSpec
from reelskit.standards import FILL_BRIGHTNESS
from support import film_spec, scene, touch

SIZE = (1080, 1920)
COVER = ["scale=cover", "crop=cover"]
BRAND = ["#FF3B30", "#F3EAD7"]
BACKGROUND = "#101018"


def film(**clip: Any) -> FilmSpec:
    return film_spec(scenes=[scene(clip={"file": "clip.mp4", "fit": "contain"} | clip)])


def luminance(value: float) -> float:
    """Return the relative luminance of a gray level as WCAG 2.2 defines it."""
    return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4


class FieldTests(unittest.TestCase):
    def test_every_kind_of_fill_takes_only_its_own_fields(self) -> None:
        for fields in (
            {},
            {"y": 640},
            {"fill": "blur", "y": 0},
            {"fill": "color", "fill_color": "#FF3B30"},
            {"fill": "gradient", "fill_color": "#FF3B30", "fill_end_color": "#101018"},
            {"fill": "image", "fill_image": "wall.jpg"},
        ):
            with self.subTest(fields):
                clip = film(**fields).scenes[0].clip
                self.assertLessEqual(fields.items(), {name: getattr(clip, name) for name in fields}.items())

    def test_wrong_fields_are_explained(self) -> None:
        more = "or more colors in work/assets/brand/theme.json"
        for message, fields in (
            ("fill, y: only for a clip with the fit contain, not cover", {"fit": "cover", "fill": "blur", "y": 640}),
            ("unknown fill 'black', use one of: blur, color, gradient, image", {"fill": "black"}),
            ("fill_color: not used with the fill blur", {"fill": "blur", "fill_color": "#FF3B30"}),
            ("fill_image: not used without a fill", {"fill_image": "wall.jpg"}),
            (f"the fill gradient needs fill_end_color, {more}", {"fill": "gradient", "fill_color": "#FF3B30"}),
            (f"the fill gradient needs fill_color and fill_end_color, {more}", {"fill": "gradient"}),
            ("the fill image needs fill_image", {"fill": "image"}),
            ("invalid fill_color: red", {"fill": "color", "fill_color": "red"}),
            (
                "invalid fill_end_color: #FFF",
                {"fill": "gradient", "fill_color": "#FF3B30", "fill_end_color": "#FFF"},
            ),
            ("y must be a whole number", {"y": "640"}),
        ):
            with self.subTest(message), self.assertRaises(ValueError) as caught:
                film(**fields)
            self.assertTrue(str(caught.exception).endswith(f"clip: {message}"), caught.exception)

    def test_place_of_the_clip_grows_with_the_output_size(self) -> None:
        for y, top in ((640, 427), (None, None)):
            clip = film(y=y).scaled(2 / 3).scenes[0].clip
            assert clip is not None
            self.assertEqual(clip.y, top)

    def test_clip_must_stand_in_the_frame(self) -> None:
        for y, problems in ((None, 0), (0, 0), (1720, 0), (-1, 1), (1721, 1)):
            with self.subTest(y=y):
                message = f"the y of the clip is {y}, it must be from 0 to 1720 px"
                self.assertEqual(Fill(y=y).problems(Path(), 1920), [message] * problems)

    def test_missing_image_is_named(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        name = "work/assets/photos/żółta ściana.jpg"
        fill = Fill(fill="image", fill_image=name)
        missing = f"missing fill image: {name} (put it in work/assets/photos)"
        self.assertEqual(fill.problems(root, 1920), [missing])
        touch(root / name)
        self.assertEqual(fill.problems(root, 1920), [])


class ColorTests(unittest.TestCase):
    def colors(self, brand: list[str], background: object = BACKGROUND, **clip: Any) -> list[object]:
        data = {"background": background, "scenes": [scene(), scene(clip=clip)]}
        shown = with_project_colors(data, brand)["scenes"][1]["clip"]
        return [shown.get("fill_color"), shown.get("fill_end_color")]

    def test_missing_colors_come_from_the_brand_and_then_from_the_film(self) -> None:
        first, second = BRAND
        for brand, clip, expected in (
            (BRAND, {"fill": "color"}, [first, None]),
            (BRAND, {"fill": "gradient"}, [first, second]),
            (BRAND, {"fill": "gradient", "fill_color": first.lower()}, [first.lower(), second]),
            (BRAND, {"fill": "gradient", "fill_end_color": "#00FF00"}, [first, "#00FF00"]),
            (BRAND[:1], {"fill": "gradient"}, [first, BACKGROUND]),
            ([BACKGROUND], {"fill": "gradient"}, [BACKGROUND, None]),
            ([], {"fill": "color"}, [BACKGROUND, None]),
            (BRAND, {"fill": "color", "fill_color": "#00FF00"}, ["#00FF00", None]),
            (BRAND, {"fill": "blur"}, [None, None]),
            (BRAND, {}, [None, None]),
        ):
            with self.subTest(brand=brand, clip=clip):
                self.assertEqual(self.colors(brand, **clip), expected)

    def test_wrong_background_is_not_taken(self) -> None:
        for value in ("black", None, 5):
            with self.subTest(value):
                self.assertEqual(self.colors([], value, fill="color"), [None, None])

    def test_data_of_another_shape_stays(self) -> None:
        shapes: tuple[Any, ...] = ([], {}, {"scenes": 1}, {"scenes": [1, {"clip": "a.mp4"}, {"clip": {"fill": []}}]})
        for data in shapes:
            with self.subTest(data):
                self.assertEqual(with_project_colors(data, BRAND), data)


class FilterTests(unittest.TestCase):
    def test_white_text_can_be_read_on_the_brightest_blur(self) -> None:
        contrast = 1.05 / (luminance(round(255 * FILL_BRIGHTNESS) / 255) + 0.05)
        self.assertGreaterEqual(contrast, 3)

    def test_blur_is_made_in_a_small_picture_of_the_same_shape(self) -> None:
        for size, small in (
            (SIZE, (135, 240)),
            ((2160, 3840), (135, 240)),
            ((720, 1280), (135, 240)),
            ((1080, 1080), (135, 135)),
            ((1920, 1080), (240, 135)),
        ):
            with self.subTest(size=size):
                self.assertEqual(blur_size(size), small)

    def test_every_background_has_the_size_and_the_frame_rate_of_the_film(self) -> None:
        gradient = Fill(fill="gradient", fill_color="#FF3B30", fill_end_color="#101018")
        for fill, parts in (
            (Fill(fill="blur"), ("scale=cover,crop=cover,", "scale=1080:1920")),
            (Fill(fill="color", fill_color="#FF3B30"), ("color=c=#FF3B30:s=1080x1920:r=30",)),
            (gradient, ("s=1080x1920:r=30:c0=#FF3B30:c1=#101018:", ":y1=1919,", "loop=loop=-1:size=1")),
            (Fill(fill="image", fill_image="wall.jpg"), ("movie=fill2.png,scale=cover,crop=cover", "settb=1/30")),
        ):
            filters = ",".join(background(fill, COVER, SIZE, 30, 2))
            for part in parts:
                with self.subTest(fill=fill.fill, part=part):
                    self.assertIn(part, filters)

    def test_only_a_blurred_background_reads_the_clip_twice(self) -> None:
        blur = on_background(Fill(fill="blur", y=640), ["scale"], ["gblur"], 1)
        self.assertTrue(blur.startswith("split[whole1][copy1];[whole1]scale[front1];[copy1]gblur[back1];"), blur)
        self.assertIn("overlay=x=(W-w)/2:y=640:shortest=1", blur)
        plain = on_background(Fill(fill="color", fill_color="#FF3B30"), ["scale"], ["color"], 0)
        self.assertTrue(plain.startswith("scale[front0];color[back0];[back0][front0]overlay="), plain)
        self.assertIn(":y=(H-h)/2:", plain)


if __name__ == "__main__":
    unittest.main()
