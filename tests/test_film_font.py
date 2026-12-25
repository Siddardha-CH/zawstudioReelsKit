import struct
import tempfile
import unittest
from pathlib import Path

from reelskit.film.font import Font, FontError, describe, load_font
from support import ROOT, character_table, tiny_font, touch

POLISH = "ąćęłńóśźżĄĆĘŁŃÓŚŹŻ"
ARCHIVO = ROOT / "examples/assets/fonts/ArchivoBlack-Regular.ttf"


def groups(*ranges: tuple[int, int, int]) -> bytes:
    """Build a subtable in format 12 from the first code, the last code and the first glyph of each range."""
    return struct.pack(">HHLLL", 12, 0, 16 + len(ranges) * 12, 0, len(ranges)) + b"".join(
        struct.pack(">3L", *part) for part in ranges
    )


class FontTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.file = Path(self.enterContext(tempfile.TemporaryDirectory())) / "Test.ttf"

    def missing(self, content: bytes, text: str) -> list[str]:
        return load_font(touch(self.file, content)).missing(text)


class CharacterTests(FontTestCase):
    def test_polish_letters_are_found_only_in_a_font_that_has_them(self) -> None:
        text = "Zażółć gęślą jaźń ZAŻÓŁĆ GĘŚLĄ JAŹŃ"
        latin = tiny_font("ZAaGgELeJjlozcsn O")
        self.assertEqual(set(self.missing(latin, text)), set(POLISH))
        self.assertEqual(self.missing(tiny_font("ZAaGgELeJjlozcsn O" + POLISH), text), [])
        self.assertEqual(load_font(ARCHIVO).missing(text), [])

    def test_characters_are_listed_once_in_the_order_of_the_text(self) -> None:
        self.assertEqual(self.missing(tiny_font("A "), "你 A好你\n好A😀"), ["你", "好", "😀"])
        self.assertEqual(load_font(ARCHIVO).missing("Wow 😀 你好"), ["😀", "你", "好"])

    def test_letters_and_accents_can_replace_each_other(self) -> None:
        cases: tuple[tuple[str, str, list[str]], ...] = (
            ("ą", "a\u0328", []),
            ("a\u0328", "ą", []),
            ("a", "a\u0328", ["ą"]),
            ("a", "ą", ["ą"]),
            ("l\u0328", "ł", ["ł"]),
            ("x", "x\u0301", ["\u0301"]),
        )
        for characters, text, missing in cases:
            with self.subTest(font=characters, text=text):
                self.assertEqual(self.missing(tiny_font(characters), text), missing)

    def test_characters_that_draw_nothing_are_not_reported(self) -> None:
        hidden = "\u00ad\u034f\u200b\u200d\u200e\u2060\ufe0f\ufeff\U000e0061"
        self.assertEqual(self.missing(tiny_font("A"), f"A{hidden}A\r\nA\u2028A"), [])

    def test_tab_and_other_spaces_need_the_space_of_the_font(self) -> None:
        text = "A A\tA\u00a0A\u2009A"
        self.assertEqual(self.missing(tiny_font("A "), text), [])
        self.assertEqual(self.missing(tiny_font("A"), text), [" ", "\t", "\u00a0", "\u2009"])

    def test_control_and_blank_characters_that_draw_a_box_are_reported(self) -> None:
        text = "\x07\x7f\u1680\u2800\u3164\ufffd"
        self.assertEqual(self.missing(tiny_font("A "), text), list(text))

    def test_no_break_hyphen_is_drawn_with_the_normal_one(self) -> None:
        self.assertEqual(self.missing(tiny_font("\u2010"), "\u2011"), [])
        self.assertEqual(self.missing(tiny_font("-"), "\u2011"), ["\u2011"])


class WidthTests(FontTestCase):
    def assert_widths(self, font: Font, widths: dict[str, float]) -> None:
        for line, expected in widths.items():
            with self.subTest(line=line):
                width = font.width(line, 100)
                assert width is not None
                self.assertAlmostEqual(width, expected, places=3)

    def test_width_is_the_sum_of_the_characters(self) -> None:
        font = load_font(touch(self.file, tiny_font(" AWi", (900, 250, 700, 1000, 300))))
        self.assert_widths(font, {"": 0, "W": 100, "iii": 90, "Wi A": 225, "A\tA": 240, "A\u00a0A": 165})

    def test_hidden_and_joined_characters_add_no_width(self) -> None:
        font = load_font(touch(self.file, tiny_font("az\u0328", (900, 500, 400, 200))))
        self.assert_widths(font, {"a\u0328z": 90, "a\u200bz": 90, "a\u00adz\ufe0f": 90, "a你": 140})

    def test_glyphs_after_the_last_width_repeat_it(self) -> None:
        self.assert_widths(load_font(touch(self.file, tiny_font("abc", (900, 600)))), {"abc": 180})

    def test_width_of_a_real_font(self) -> None:
        self.assert_widths(load_font(ARCHIVO), {"ZAWStudio": 600, "iiiiiiiiii": 333, "WWWWWWWWWW": 1000})

    def test_font_without_usable_widths_still_names_its_characters(self) -> None:
        font = tiny_font("A", (900, 500))
        for name, content in (
            ("no widths", tiny_font("A")),
            ("no head", font.replace(b"head", b"none")),
            ("no hhea", font.replace(b"hhea", b"none")),
            ("no hmtx", font.replace(b"hmtx", b"none")),
            ("cut off", font[:-1]),
            ("no units", font.replace(struct.pack(">H", 1000), bytes(2))),
        ):
            with self.subTest(name):
                self.assertIsNone(load_font(touch(self.file, content)).width("A", 100))
                self.assertEqual(self.missing(content, "AB"), ["B"])


class FontFileTests(FontTestCase):
    def test_both_formats_give_the_same_glyphs(self) -> None:
        ranges = groups((0x41, 0x43, 1), (0x1F600, 0x1F601, 4))
        font = load_font(touch(self.file, tiny_font({(3, 10): ranges})))
        self.assertEqual([font.glyph(ord(char)) for char in "@ABCD😀😁😂"], [0, 1, 2, 3, 0, 4, 5, 0])
        font = load_font(touch(self.file, tiny_font("ABCż")))
        self.assertEqual([font.glyph(ord(char)) for char in "@ABCDżž😀"], [0, 1, 2, 3, 0, 4, 0, 0])

    def test_glyph_zero_in_a_list_of_glyphs_is_missing(self) -> None:
        ends, starts, shifts, offsets, glyphs = (0x63, 0xFFFF), (0x61, 0xFFFF), (10, 1), (4, 0), (5, 0, 7)
        values = (4, 38, 0, 4, 0, 0, 0, *ends, 0, *starts, *shifts, *offsets, *glyphs)
        font = load_font(touch(self.file, tiny_font({(3, 1): struct.pack(f">{len(values)}H", *values)})))
        self.assertEqual([font.glyph(ord(char)) for char in "`abcd"], [0, 15, 0, 17, 0])
        self.assertEqual(font.missing("abc"), ["b"])

    def test_best_unicode_table_is_used(self) -> None:
        small, other = character_table("a"), character_table("b")
        for tables, drawn in (
            ({(0, 3): other, (1, 0): b"", (3, 1): small, (3, 10): groups((0x62, 0x62, 1))}, "b"),
            ({(0, 3): other, (3, 1): small}, "a"),
            ({(0, 3): small, (1, 0): other}, "a"),
            ({(0, 4): groups((0x61, 0x61, 1)), (3, 1): other}, "a"),
        ):
            with self.subTest(tables=list(tables)):
                self.assertEqual(self.missing(tiny_font(tables), "ab"), ["ab".replace(drawn, "")])

    def test_every_character_is_missing_in_a_font_of_symbols(self) -> None:
        for tables in ({(3, 0): character_table("\uf041")}, {(1, 0): character_table("A")}, {}):
            with self.subTest(tables=list(tables)):
                self.assertEqual(self.missing(tiny_font(tables), "A \uf041"), ["A", " ", "\uf041"])

    def test_first_font_of_a_collection_is_used(self) -> None:
        def moved(font: bytes, start: int) -> bytes:
            return font[:20] + struct.pack(">L", start + 28) + font[24:]

        first, second = tiny_font("A"), tiny_font("B")
        head = struct.pack(">4s4L", b"ttcf", 0x10000, 2, 20, 20 + len(first))
        content = head + moved(first, 20) + moved(second, 20 + len(first))
        self.assertEqual(self.missing(content, "AB"), ["B"])

    def test_wrong_files_have_a_reason(self) -> None:
        font = tiny_font("A")
        for content, reason in (
            (b"", "is not a TrueType or OpenType font"),
            (b"wOFF" + bytes(40), "is not a TrueType or OpenType font"),
            (b"OTTO", "is damaged"),
            (font[:20], "is cut off"),
            (font[:-1], "is cut off"),
            (font[:24] + b"\xff\xff\xff\xff" + font[28:], "is damaged"),
            (font.replace(b"cmap", b"glyf"), "has no table of characters"),
            (tiny_font({(3, 1): struct.pack(">H", 6)}), "has its table of characters in an unknown format"),
            (tiny_font({(3, 10): groups()[:12] + b"\xff\xff\xff\xff"}), "is damaged"),
        ):
            with self.subTest(reason=reason, size=len(content)), self.assertRaises(FontError) as caught:
                load_font(touch(self.file, content))
            self.assertEqual(str(caught.exception), reason)
        with self.assertRaisesRegex(FontError, "cannot be opened: "):
            load_font(self.file.with_name("none.ttf"))

    def test_damage_never_ends_with_another_error(self) -> None:
        for font in (tiny_font("Aż", (900, 500)), tiny_font({(3, 10): groups((0x41, 0x5A, 1))})):
            damaged = [font[:size] for size in range(len(font))]
            damaged += [
                font[:place] + bytes([value]) + font[place + 1 :] for place in range(len(font)) for value in (0, 255)
            ]
            for content in damaged:
                try:
                    self.missing(content, "Aż😀\uffff")
                except FontError as error:
                    self.assertRegex(str(error), "^(is|has) ")


class DescriptionTests(unittest.TestCase):
    def test_every_character_has_its_code(self) -> None:
        self.assertEqual(
            describe("a.ttf", ["ą", "你", "😀", " ", "\t", "\u0301", "\uf061"]),
            "characters missing in a.ttf, use another font or change the text: "
            "ą (U+0105), 你 (U+4F60), 😀 (U+1F600), U+0020, U+0009, U+0301, U+F061",
        )

    def test_long_list_is_cut(self) -> None:
        ten = ", ".join(f"{char} (U+{ord(char):04X})" for char in "ABCDEFGHIJ")
        self.assertTrue(describe("a.ttf", "ABCDEFGHIJ").endswith(f": {ten}"))
        self.assertTrue(describe("a.ttf", "ABCDEFGHIJKL").endswith(f": {ten} and 2 more"))


if __name__ == "__main__":
    unittest.main()
