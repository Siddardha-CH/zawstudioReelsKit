import json
import re
import tempfile
import unittest
from base64 import b64decode, b64encode
from hashlib import sha256
from html.parser import HTMLParser
from pathlib import Path
from subprocess import CompletedProcess
from unittest import mock

from reelskit.delivery import review_page
from reelskit.delivery.footage import Clip
from reelskit.delivery.review_page import TEMPLATE, Check, Part, Review, build, picture_kbps, small_size
from reelskit.standards import MAX_DURATION_S, MAX_NOTE_LENGTH, MAX_NOTES, REVIEW_PAGE_MEGABYTES, REVIEW_WIDTH

HOSTILE = "\"quoted\" 'name' </title></script><script>alert(1)</script><!-- &amp; $data \u2028"
CLIP = Clip("reel.mp4", 1080, 1920, 10, 30, None)


def review(project: str = "reel", text: str = "Hello") -> Review:
    parts = (Part(1, 0, 2, text, 0.4), Part(2, 2, 4, "Bye", 2.4))
    return Review(project, "0123456789ab", "scene", parts, (Check("Length", text, True),))


class Page(HTMLParser):
    """Collect the elements that matter for safety, the way a browser reads them."""

    def __init__(self, page: str) -> None:
        super().__init__()
        self.elements: list[tuple[str, dict[str, str | None]]] = []
        self.inside: dict[str, str] = {}
        self._open = ""
        self.feed(page)
        self.close()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        self.elements.append((tag, values))
        self._open = (values.get("id") or tag) if tag in ("script", "style", "title", "h1") else ""

    def handle_endtag(self, tag: str) -> None:
        self._open = ""

    def handle_data(self, data: str) -> None:
        if self._open:
            self.inside[self._open] = self.inside.get(self._open, "") + data

    def policy(self) -> str:
        return next(str(attrs["content"]) for _, attrs in self.elements if "http-equiv" in attrs)


class ReviewPageTests(unittest.TestCase):
    def test_policy_allows_only_the_code_and_the_film_of_the_page(self) -> None:
        page = Page(build(review(), CLIP, b"film"))
        rules = dict(rule.split(" ", 1) for rule in page.policy().split("; "))
        code, look = (
            f"'sha256-{b64encode(sha256(page.inside[name].encode()).digest()).decode()}'"
            for name in ("script", "style")
        )
        self.assertEqual(
            rules,
            {
                "default-src": "'none'",
                "script-src": code,
                "style-src": look,
                "media-src": "blob:",
                "base-uri": "'none'",
                "form-action": "'none'",
            },
        )

    def test_page_has_no_address_and_no_way_to_send(self) -> None:
        page = build(review(), CLIP, b"film")
        self.assertEqual(
            [attrs for _, attrs in Page(page).elements if {"src", "href", "action", "style"} & set(attrs)], []
        )
        for word in ("http:", "https:", "fetch(", "XMLHttpRequest", "sendBeacon", "WebSocket", "url(", "@import"):
            self.assertNotIn(word, page)

    def test_project_text_cannot_leave_its_place(self) -> None:
        plain, page = (Page(build(review(*texts), CLIP, b"film")) for texts in (("reel", "Hello"), (HOSTILE, HOSTILE)))
        self.assertEqual([tag for tag, _ in page.elements], [tag for tag, _ in plain.elements])
        self.assertEqual(page.inside["script"], plain.inside["script"])
        self.assertEqual((page.inside["title"], page.inside["h1"]), (f"Review of {HOSTILE}", HOSTILE))
        data = json.loads(page.inside["review"])
        self.assertEqual((data["project"], data["parts"][0]["text"], data["checks"][0]["result"]), (HOSTILE,) * 3)
        self.assertEqual(data["file"], f"{HOSTILE}.notes.json")

    def test_film_and_limits_are_inside(self) -> None:
        film = bytes(range(256)) * 5
        page = Page(build(review(), CLIP, film))
        self.assertEqual(b64decode(page.inside["film-data"]), film)
        self.assertEqual(json.loads(page.inside["review"])["max_notes"], MAX_NOTES)
        field = next(attrs for tag, attrs in page.elements if tag == "textarea")
        self.assertEqual(field["maxlength"], str(MAX_NOTE_LENGTH))

    def test_page_says_that_the_film_is_a_small_copy(self) -> None:
        self.assertIn("540 x 960 instead of 1080 x 1920", build(review(), CLIP, b""))
        self.assertNotIn("small copy", build(review(), Clip("reel.mp4", 540, 960, 10, 30, None), b""))

    def test_style_knows_the_shape_of_the_film(self) -> None:
        for width, height, shape in ((1080, 1920, "0.5625"), (1080, 1350, "0.8"), (1920, 1080, "1.77778")):
            with self.subTest(width=width, height=height):
                page = Page(build(review(), Clip("reel.mp4", width, height, 10, 30, None), b""))
                self.assertIn(f"--film-shape: {shape};", page.inside["style"])

    def test_code_has_no_comments_and_uses_only_elements_of_the_page(self) -> None:
        html, style, script = ((TEMPLATE / name).read_text("utf-8") for name in ("page.html", "page.css", "page.js"))
        for text, mark in ((html, "<!--"), (style, "/*"), (script, "//"), (script, "/*"), (script, "</")):
            self.assertNotIn(mark, text)
        names = set(re.findall(r'element\("([a-z-]+)"\)', script))
        self.assertGreater(len(names), 10)
        self.assertLessEqual(names, set(re.findall(r'\bid="([a-z-]+)"', html)))


class SmallFilmTests(unittest.TestCase):
    def test_small_film_keeps_its_shape_and_is_never_enlarged(self) -> None:
        sizes = {(1080, 1920): (540, 960), (720, 1280): (540, 960), (405, 721): (404, 720), (1, 1): (2, 2)}
        sizes |= {(1920, 1080): (960, 540), (1080, 1350): (540, 676), (1080, 1080): (540, 540), (640, 360): (640, 360)}
        for (width, height), expected in sizes.items():
            with self.subTest(width=width, height=height):
                self.assertEqual(small_size(Clip("a", width, height, 1, 30, None)), expected)

    def test_page_with_a_film_of_any_length_stays_below_the_limit(self) -> None:
        for duration in (3, 10, 30, 60, 120, MAX_DURATION_S):
            with self.subTest(duration=duration):
                kbps = picture_kbps(duration)
                self.assertGreater(kbps, 400)
                film = (kbps * (duration + 1) + review_page.SOUND_KBPS * duration) * 1000 / 8
                self.assertLess(film * 4 / 3, REVIEW_PAGE_MEGABYTES * 1e6 - 150_000)
        self.assertEqual((REVIEW_WIDTH, REVIEW_PAGE_MEGABYTES), (540, 16))

    def test_failed_encoder_leaves_no_page(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "reel.review.html"
            failed = CompletedProcess([], 1, "", "Unknown encoder")
            with (
                mock.patch("subprocess.run", return_value=failed) as run,
                self.assertRaisesRegex(RuntimeError, "small film for the page: Unknown encoder"),
            ):
                review_page.save(review(), Path("reel.mp4"), CLIP, out)
            self.assertEqual(list(Path(folder).iterdir()), [])
            command = run.call_args.args[0]
            self.assertEqual(command[command.index("-map_metadata") + 1], "-1")


if __name__ == "__main__":
    unittest.main()
