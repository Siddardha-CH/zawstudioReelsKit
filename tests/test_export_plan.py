import argparse
import contextlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from reelskit.cli import export_plan
from reelskit.delivery.footage import Clip, Footage
from reelskit.schema import SpecError
from support import scene, tiny_font, touch

REEL = {"slug": "reel", "format": "9:16", "duration_s": 4, "elements": [], "fps": "auto", "resolution": "auto"}
FILM = {"duration_s": 4, "size": [1080, 1920], "background": "#101018", "font": "Main.ttf"}


class PlanTests(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(contextlib.chdir(self.enterContext(tempfile.TemporaryDirectory())))
        self.project = Path("reel")
        self.film = self.project / "data" / "film.json"
        touch(Path("Main.ttf"), tiny_font("A"))
        self.write()

    def write(self, reel: dict[str, Any] | None = None, **changes: Any) -> None:
        touch(self.film.with_name("reel.json"), json.dumps(REEL | (reel or {})).encode())
        touch(self.film, json.dumps(FILM | {"scenes": [scene(end=4, **changes)]}).encode())

    def targets(self, platforms: str | None, **options: Any) -> list[export_plan.Target]:
        names = platforms and export_plan.platform_list(platforms)
        given = {"fps": None, "size": None, "quality": None, "ratio": None, "platform": names} | options
        return export_plan.targets(argparse.Namespace(project_dir=self.project, **given))

    def groups(self, platforms: str) -> list[list[str]]:
        found = export_plan.pictures(self.film, self.targets(platforms))
        return [[target.name for target in picture.targets] for picture in found]

    def test_list_takes_spaces_the_shared_name_and_every_platform_once(self) -> None:
        self.assertEqual(export_plan.platform_list("x, tiktok,x"), ("x", "tiktok"))
        self.assertEqual(export_plan.platform_list("tiktok,all"), ("tiktok", "instagram", "youtube"))
        for text in ("", "x,", "cinema"):
            with self.subTest(text), self.assertRaisesRegex(argparse.ArgumentTypeError, "unknown platform"):
                export_plan.platform_list(text)

    def test_every_platform_gets_its_own_settings_and_folder(self) -> None:
        youtube, x = self.targets("youtube,x")
        self.assertEqual((youtube.settings.size.name, x.settings.size.name), ("1080p", "720p"))
        self.assertEqual(x.film, self.project / "out" / "x" / "reel.mp4")
        square = self.targets("x", ratio="1:1", size="1080p")[0]
        self.assertEqual((square.film.name, square.settings.size.width), ("reel.1x1.mp4", 1080))
        self.assertEqual(square.settings.size.height, 1080)

    def test_project_names_the_platforms_without_the_option(self) -> None:
        self.assertEqual([target.name for target in self.targets(None)], ["instagram", "tiktok", "youtube"])
        self.write({"platform": "pinterest"})
        self.assertEqual([target.name for target in self.targets(None)], ["pinterest"])

    def test_footage_is_analysed_once_for_all_platforms(self) -> None:
        footage = Footage((Clip("film.mov", 2160, 3840, 10, 30, 30),), ())
        with mock.patch("reelskit.cli.export_plan.scan", return_value=footage) as scan:
            found = {target.name: target.settings.size.name for target in self.targets("tiktok,youtube,x")}
        scan.assert_called_once()
        self.assertEqual(found, {"tiktok": "1080p", "youtube": "4k", "x": "720p"})

    def test_platforms_share_a_render_unless_a_text_moves(self) -> None:
        self.write(y=900)
        self.assertEqual(self.groups("x,tiktok,youtube"), [["tiktok", "youtube", "x"]])
        self.write(place="lower-third")
        self.assertEqual(self.groups("instagram,tiktok,x"), [["instagram", "x"], ["tiktok"]])

    def test_page_of_an_animated_film_looks_the_same_everywhere(self) -> None:
        motion = touch(self.film.with_name("motion.json"), b'{"page": "page.html", "duration": 4}')
        picture = export_plan.pictures(motion, self.targets("x,tiktok,youtube"))[0]
        self.assertEqual([target.name for target in picture.targets], ["tiktok", "youtube", "x"])
        self.assertEqual(picture.settings.platform.name, "tiktok")
        self.assertEqual([platform.name for platform in picture.settings.others], ["youtube", "x"])

    def test_problem_of_one_platform_stops_the_export_and_names_it(self) -> None:
        low = {"name": "title", "x": 130, "width": 820, "y": 250, "height": 200}
        self.write({"elements": [low]}, y=900)
        export_plan.require_valid(self.project, self.targets("tiktok"))
        with self.assertRaises(SpecError) as found:
            export_plan.require_valid(self.project, self.targets("tiktok,instagram"))
        self.assertEqual(len(found.exception.problems), 1)
        self.assertRegex(found.exception.problems[0], "^for instagram: title: top edge at 250 px")

    def test_blocked_places_are_found_before_the_render(self) -> None:
        found = self.targets("tiktok,x")
        export_plan.require_writable(self.film, found)
        blocked = touch(self.project / "out" / "x")
        with self.assertRaisesRegex(ValueError, "needs the folder .*x, but a file has this name"):
            export_plan.require_writable(self.film, found)
        blocked.unlink()
        film = touch(found[1].film)
        with mock.patch.object(os, "access", return_value=False), self.assertRaisesRegex(OSError, "cannot replace"):
            export_plan.require_writable(self.film, found)
        self.write(y=900, clip={"file": film.as_posix()})
        with self.assertRaisesRegex(ValueError, "the film uses .*reel.mp4"):
            export_plan.require_writable(self.film, found)


if __name__ == "__main__":
    unittest.main()
