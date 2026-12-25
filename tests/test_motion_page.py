import tempfile
import unittest
from pathlib import Path

from reelskit.motion.page import font_files
from support import ROOT, touch

PAGE = "projects/reel/film/index.html"
LINK = '<link rel="stylesheet" href="style.css" />'


class FontFileTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for name in ("assets/A.ttf", "assets/B b.OTF", "assets/C.woff2"):
            touch(self.root / name)

    def fonts(self, page: str, style: str = "") -> list[str]:
        touch(self.root / PAGE).write_text(page, encoding="utf-8")
        (self.root / PAGE).with_name("style.css").write_text(style, encoding="utf-8")
        return font_files(PAGE, self.root)

    def test_example_uses_its_own_font(self) -> None:
        self.assertEqual(
            font_files("examples/animated-film/film/index.html", ROOT),
            ["examples/assets/fonts/ArchivoBlack-Regular.ttf"],
        )

    def test_fonts_come_from_the_page_and_its_stylesheets(self) -> None:
        style = """
            /* @font-face { src: url(old.woff2); } */
            @font-face { src: local('B'), url('../../../assets/C.woff2'), url("/assets/B%20b.OTF?v=2"); }
            @font-face { src: url(../../../assets/A.ttf) format('truetype'); }
        """
        inline = "<style>@font-face { src: url( '/assets/A.ttf' ) }</style>"
        self.assertEqual(self.fonts(LINK, style), ["assets/B b.OTF", "assets/A.ttf"])
        self.assertEqual(self.fonts(inline + LINK, style), ["assets/A.ttf", "assets/B b.OTF"])
        self.assertEqual(
            self.fonts("<link href=style.css?v=1 rel=stylesheet>", style), ["assets/B b.OTF", "assets/A.ttf"]
        )

    def test_nothing_is_known_about_other_fonts(self) -> None:
        known = "@font-face { src: url(/assets/A.ttf); }"
        self.assertEqual(self.fonts(LINK, known), ["assets/A.ttf"])
        self.assertEqual(self.fonts(LINK), [])
        for source in (
            "url(/assets/C.woff2)",
            "url(/assets/missing.ttf)",
            "url(https://example.com/A.ttf)",
            "url(data:font/ttf;base64,AAEAAA==)",
            "local('Arial')",
        ):
            with self.subTest(source=source):
                self.assertEqual(self.fonts(LINK, f"{known} @font-face {{ src: {source}; }}"), [])
        remote = '<link rel="stylesheet" href="https://example.com/fonts?family=A">'
        self.assertEqual(self.fonts(LINK + remote, known), [])
        self.assertEqual(font_files("missing.html", self.root), [])
        self.assertEqual(font_files("", self.root), [])


if __name__ == "__main__":
    unittest.main()
