import os
import tempfile
import unittest
from pathlib import Path

from reelskit.motion.access import (
    HIDDEN,
    LINKED,
    MISSING,
    OUTSIDE,
    PROJECT_FILE,
    TOO_WIDE,
    UNCLEAR,
    UNREADABLE,
    Access,
    Refused,
    film_access,
    problems,
    project_folder,
)
from reelskit.motion.spec import load_spec
from support import ROOT, link, touch

PROJECT = "work/projects/demo"
PAGE = f"{PROJECT}/film/index.html"
OTHER = "work/projects/demo-2"


class AccessTestCase(unittest.TestCase):
    def setUp(self) -> None:
        temporary = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root, self.outside = temporary / "kit", temporary / "outside"
        for file in (PAGE, f"{PROJECT}/data/motion.json", f"{OTHER}/data/motion.json", f"{OTHER}/private.txt"):
            touch(self.root / file)
        touch(self.outside / "private.txt")

    def access(self, *allow_folders: str, page: str = PAGE) -> Access:
        return film_access(self.root, page, allow_folders)

    def assert_open(self, access: Access, *paths: str) -> None:
        for path in paths:
            with self.subTest(open=path):
                self.assertTrue(access.locate(path).samefile(self.root / path))

    def assert_refused(self, access: Access, reason: str, *paths: str) -> None:
        for path in paths:
            with self.subTest(refused=path):
                self.assertEqual(self.refusal(access, path), reason)

    def refusal(self, access: Access, path: str) -> str:
        with self.assertRaises(Refused) as error:
            access.locate(path)
        return str(error.exception)


class OpenFolderTests(AccessTestCase):
    def test_own_project_and_shared_assets_are_open(self) -> None:
        touch(self.root / "work/assets/fonts/brand.ttf")
        self.assert_open(self.access(), PAGE, f"{PROJECT}/data/motion.json", "work/assets/fonts/brand.ttf")
        self.assertEqual(self.access().find("/@reelskit/motion.js").name, "motion.js")

    def test_everything_else_is_closed_whether_it_exists_or_not(self) -> None:
        touch(self.root / "notes.txt")
        closed = (f"{OTHER}/private.txt", "work/projects/none/a.txt", "work/projects", "notes.txt", "none.txt", "", "/")
        self.assert_refused(self.access(), OUTSIDE, *closed)

    def test_missing_file_and_folder_inside_are_not_found(self) -> None:
        touch(self.root / PROJECT / "intro/index.html")
        for path in (PROJECT, f"{PROJECT}/intro/", f"{PROJECT}/none.png", "work/assets/none.png"):
            with self.subTest(path), self.assertRaises(FileNotFoundError):
                self.access().locate(path)

    def test_project_is_the_nearest_folder_with_film_data(self) -> None:
        inner = f"{PROJECT}/teaser/film/index.html"
        for file in (inner, f"{PROJECT}/teaser/data/motion.json"):
            touch(self.root / file)
        self.assertEqual(project_folder(self.root, inner), Path(PROJECT, "teaser"))
        self.assert_open(self.access(page=inner), inner)
        self.assert_refused(self.access(page=inner), OUTSIDE, PAGE)

    def test_command_can_run_inside_the_project(self) -> None:
        root = self.root / PROJECT
        self.assertEqual(problems(root, "film/index.html", ()), [])
        self.assertTrue(film_access(root, "film/index.html").locate("data/motion.json").is_file())

    def test_page_outside_a_project_opens_nothing_by_itself(self) -> None:
        for page in ("index.html", "work/projects/index.html", "pages/index.html"):
            touch(self.root / page)
            message = f"motion.json: the film cannot open the page {page}: {OUTSIDE}"
            with self.subTest(page):
                self.assertEqual(problems(self.root, page, ()), [message])
        self.assertEqual(problems(self.root, "pages/index.html", ["pages"]), [])

    def test_film_data_in_the_main_folder_does_not_open_all_projects(self) -> None:
        for file in ("index.html", PROJECT_FILE, "work/projects/index.html", "work/projects" / PROJECT_FILE):
            touch(self.root / file)
        for page in ("index.html", "work/projects/index.html"):
            self.assertIsNone(project_folder(self.root, page))
            self.assert_refused(self.access(page=page), OUTSIDE, page, f"{OTHER}/private.txt")

    def test_page_that_is_missing_is_left_to_the_other_checks(self) -> None:
        self.assertEqual(problems(self.root, f"{PROJECT}/film/none.html", ()), [])


class PrivateNameTests(AccessTestCase):
    def test_names_with_a_dot_stay_private_in_every_open_folder(self) -> None:
        paths = [f"{PROJECT}/.env", f"{PROJECT}/.git/config", "work/assets/.env", "brand/.env", f"{PROJECT}/.none"]
        for path in paths[:-1]:
            touch(self.root / path)
        self.assert_refused(self.access("brand"), HIDDEN, *paths)

    def test_cache_of_the_kit_is_open(self) -> None:
        clip = f"{PROJECT}/.cache/clips/0001.jpg"
        touch(self.root / clip)
        self.assert_open(self.access(), clip)

    def test_folder_above_the_kit_may_have_a_dot(self) -> None:
        root = self.root / ".kit"
        for file in (PAGE, f"{PROJECT}/data/motion.json"):
            touch(root / file)
        self.assertEqual(problems(root, PAGE, ()), [])


class NamedFolderTests(AccessTestCase):
    def test_named_folder_is_open_and_its_neighbours_are_not(self) -> None:
        for file in ("brand/fonts/a.ttf", "brand/list.txt", "brand/fonts-old/a.ttf"):
            touch(self.root / file)
        for name in ("brand/fonts", "brand/fonts/", "./brand/fonts"):
            self.assertEqual(problems(self.root, PAGE, [name]), [])
            self.assert_open(self.access(name), "brand/fonts/a.ttf")
            self.assert_refused(self.access(name), OUTSIDE, "brand/list.txt", "brand/fonts-old/a.ttf")

    def test_folder_that_cannot_be_opened_is_named_with_the_reason(self) -> None:
        touch(self.root / "brand/.git/config")
        touch(self.root / "brand/a.txt")
        cases = {
            "": TOO_WIDE,
            ".": TOO_WIDE,
            "/": TOO_WIDE,
            "work": TOO_WIDE,
            "work/projects": TOO_WIDE,
            "../outside": UNCLEAR,
            "brand/../../outside": UNCLEAR,
            "brand/.git": HIDDEN,
            "brand/none": MISSING,
            "brand/a.txt": MISSING,
        }
        for name, reason in cases.items():
            with self.subTest(name):
                message = f"motion.json: allow_folders cannot open {name}: {reason}"
                self.assertEqual(problems(self.root, PAGE, [name]), [message])
                self.assertRaisesRegex(Refused, reason, self.access, name)

    def test_animated_example_names_the_folder_that_it_shares(self) -> None:
        spec = load_spec(ROOT / "examples/animated-film/data/motion.json")
        self.assertEqual(problems(ROOT, spec.page, spec.allow_folders), [])
        access = film_access(ROOT, spec.page, spec.allow_folders)
        self.assertTrue(access.locate("examples/assets/fonts/ArchivoBlack-Regular.ttf").is_file())
        self.assert_refused(access, OUTSIDE, "examples/text-film/data/film.json")


class LinkTests(AccessTestCase):
    def test_folder_link_that_leads_outside_is_refused(self) -> None:
        link(self.root / PROJECT / "film/other", self.root / OTHER)
        link(self.root / "work/assets/away", self.outside)
        paths = (f"{PROJECT}/film/other/private.txt", "work/assets/away/private.txt", "work/assets/away/none.txt")
        self.assert_refused(self.access(), LINKED, *paths)

    def test_file_link_that_leads_outside_is_refused(self) -> None:
        link(self.root / PROJECT / "film/logo.svg", self.root / OTHER / "private.txt")
        self.assert_refused(self.access(), LINKED, f"{PROJECT}/film/logo.svg")

    def test_link_that_stays_inside_is_open(self) -> None:
        touch(self.root / "work/assets/logos/logo.svg")
        link(self.root / PROJECT / "film/logos", self.root / "work/assets/logos")
        self.assert_open(self.access(), f"{PROJECT}/film/logos/logo.svg")

    def test_link_does_not_open_a_private_name(self) -> None:
        touch(self.root / PROJECT / ".git/config")
        link(self.root / PROJECT / "film/git", self.root / PROJECT / ".git")
        self.assert_refused(self.access(), HIDDEN, f"{PROJECT}/film/git/config")

    def test_project_and_shared_assets_can_be_links_themselves(self) -> None:
        for file in ("project/data/motion.json", "project/index.html", "project/private/a.txt", "assets/logo.svg"):
            touch(self.outside / file)
        link(self.root / "work/projects/linked", self.outside / "project")
        link(self.root / "work/assets", self.outside / "assets")
        page = "work/projects/linked/index.html"
        self.assertEqual(problems(self.root, page, ()), [])
        self.assert_open(self.access(page=page), page, "work/assets/logo.svg")
        self.assert_refused(self.access(page=page), OUTSIDE, PAGE)

    def test_named_folder_cannot_be_a_link_to_the_outside_or_to_all_projects(self) -> None:
        for name, target, reason in (
            ("away", self.outside, LINKED),
            ("all", self.root / "work/projects", TOO_WIDE),
            ("main", self.root, TOO_WIDE),
        ):
            link(self.root / name, target)
            with self.subTest(name):
                self.assertRaisesRegex(Refused, reason, self.access, name)

    def test_loop_of_links_is_refused(self) -> None:
        loop = self.root / PROJECT / "loop"
        link(loop, loop)
        self.assert_refused(self.access(), UNREADABLE, f"{PROJECT}/loop", f"{PROJECT}/loop/a.png")


@unittest.skipUnless(os.name == "nt", "only Windows reads these names in its own way")
class WindowsNameTests(AccessTestCase):
    def test_other_ways_to_write_a_path_are_refused(self) -> None:
        self.assert_refused(
            self.access(),
            UNCLEAR,
            f"{PROJECT}/film\\..\\..\\demo-2\\private.txt",
            f"{PROJECT}/film/index.html::$DATA",
            f"{PROJECT}/film/index.html.",
            f"{PROJECT}/film/index.html ",
            f"{PROJECT}/film/C:index.html",
            f"{PROJECT}/film/NUL",
            f"{PROJECT}/film/con.html",
            "C:/Windows/win.ini",
            "\\\\localhost\\c$",
        )

    def test_letter_case_does_not_matter(self) -> None:
        self.assert_open(self.access(), PAGE.upper())
        self.assert_refused(self.access(), OUTSIDE, f"{OTHER}/private.txt".upper())


if __name__ == "__main__":
    unittest.main()
