import unittest

from reelskit.project.licenses import KIT_LICENSE, LICENSES, VERSIONS, read_license

CC = "https://creativecommons.org"


class LicenseTests(unittest.TestCase):
    def assert_license(self, name: str, link: str, *spellings: str) -> None:
        for spelling in spellings:
            with self.subTest(spelling):
                found = read_license(spelling)
                self.assertEqual((found.name, found.link, found.known), (name, link, True))

    def test_attribution_in_common_spellings(self) -> None:
        self.assert_license(
            "CC BY 4.0",
            f"{CC}/licenses/by/4.0/",
            *("CC BY 4.0", "CC-BY-4.0", "cc by 4", "CCBY 4.0", "BY 4.0", "  CC  BY v4.0 ", "Licensed under CC BY 4.0."),
            *("Attribution 4.0 International (CC BY 4.0)", "Creative Commons Attribution 4.0 International"),
            *(f"{CC}/licenses/by/4.0/", f"{CC}/licenses/by/4.0/deed.pl", f"{CC}/licenses/by/4.0/legalcode.en"),
        )

    def test_combinations_in_any_order(self) -> None:
        names = {
            "by-sa": ("CC BY-SA 3.0", "Creative Commons Attribution-ShareAlike 3.0 Unported", "cc by sa 3.0"),
            "by-nc": ("BY-NC 3.0", "Attribution-NonCommercial 3.0", "CC Attribution Non-Commercial 3.0"),
            "by-nd": ("CC-BY-ND-3.0", "Creative Commons Attribution-NoDerivs 3.0", "CC BY No Derivatives 3.0"),
            "by-nc-sa": ("CC BY-NC-SA 3.0", "CC BY-SA-NC 3.0", f"{CC}/licenses/by-nc-sa/3.0/"),
            "by-nc-nd": ("CC BY-ND-NC 3.0", "Creative Commons Attribution-NonCommercial-NoDerivatives 3.0"),
        }
        for rules, spellings in names.items():
            self.assert_license(f"CC {rules.upper()} 3.0", f"{CC}/licenses/{rules}/3.0/", *spellings)

    def test_a_rule_after_the_version_is_not_lost(self) -> None:
        self.assert_license("CC BY-NC 4.0", f"{CC}/licenses/by-nc/4.0/", "CC BY 4.0 (NonCommercial)", "CC BY 4.0, NC")
        self.assert_license("CC BY-NC-ND 3.0 PL", f"{CC}/licenses/by-nc-nd/3.0/pl/", "CC BY-NC 3.0 No Derivatives PL")

    def test_a_license_of_one_country_keeps_its_own_text(self) -> None:
        polish = ("CC BY-SA 3.0 PL", "cc-by-sa-3.0-pl", f"{CC}/licenses/by-sa/3.0/pl/")
        self.assert_license("CC BY-SA 3.0 PL", f"{CC}/licenses/by-sa/3.0/pl/", *polish)
        self.assert_license("CC BY 4.0", f"{CC}/licenses/by/4.0/", "CC BY 4.0 PL")

    def test_an_unclear_version_gives_no_link(self) -> None:
        self.assert_license("CC BY", "", "CC BY", "CC-BY", "Creative Commons Attribution", "CC BY, 2024", "CC BY 7.0")
        self.assert_license("CC BY-NC-ND", "", "BY-NC-ND")

    def test_licenses_without_attribution(self) -> None:
        self.assert_license(
            "CC0 1.0",
            f"{CC}/publicdomain/zero/1.0/",
            *("CC0", "cc0-1.0", "CC Zero", "Creative Commons Zero v1.0 Universal", f"{CC}/publicdomain/zero/1.0/"),
            "CC0 1.0 Universal (CC0 1.0) Public Domain Dedication",
        )
        mark = f"{CC}/publicdomain/mark/1.0/"
        self.assert_license("Public Domain Mark 1.0", mark, "Public Domain Mark 1.0", "PDM", mark)
        self.assert_license("public domain", "", "Public domain", "public-domain")
        font = "https://openfontlicense.org/open-font-license-official-text/"
        ofl = ("OFL", "OFL-1.1", "SIL Open Font License 1.1", "SIL OFL 1.1", "Open Font Licence")
        self.assert_license("SIL Open Font License 1.1", font, *ofl)
        self.assert_license("own work", "", "own work", "Own", "my own work, all rights reserved")
        self.assert_license(KIT_LICENSE, "https://opensource.org/license/mit", KIT_LICENSE)

    def test_other_texts_are_unknown_and_kept(self) -> None:
        texts = (
            "Pixabay Content License",
            "by Jan Kowalski",
            "used with permission by the author",
            "MIT",
            "Attribution",
            "not public domain",
            "not in the public domain",
        )
        for text in (*texts, "Creative Commons", "CC BY-SA-ND 4.0", "CC Sampling Plus 1.0", "Owned by a label"):
            with self.subTest(text):
                found = read_license(text)
                self.assertEqual((found.name, found.known, found.needs_author, found.link), (text, False, False, ""))

    def test_the_rules_follow_from_the_parts_of_the_name(self) -> None:
        for name, terms in LICENSES.items():
            parts = name.partition("CC ")[2].split("-")
            with self.subTest(name):
                self.assertEqual(terms.needs_author, "BY" in parts)
                self.assertEqual(terms.commercial_use, "NC" not in parts)
                self.assertEqual(terms.changes, "ND" not in parts)
                self.assertEqual(terms.share_alike, "SA" in parts)

    def test_every_published_version_has_a_link(self) -> None:
        for version in VERSIONS:
            self.assertEqual(read_license(f"CC BY {version}").link, f"{CC}/licenses/by/{version}/")
