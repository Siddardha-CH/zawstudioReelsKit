import contextlib
import io
import json
import tempfile
import unittest
from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest import mock

from reelskit.cli import console
from reelskit.cli.app import main
from reelskit.delivery.loop import Loop
from reelskit.delivery.output import replacing
from reelskit.delivery.settings import Settings
from reelskit.film.providers import FfmpegProvider
from reelskit.project.versions import FilmFacts
from reelskit.sound.meter import SoundLevels
from support import scene, tiny_font, touch

PROJECT = Path("reel")
OUT = PROJECT / "out"
REEL = {"slug": "reel", "format": "9:16", "duration_s": 4, "elements": [], "fps": "auto", "resolution": "auto"}
FILM = {"duration_s": 4, "size": [1080, 1920], "background": "#101018", "font": "Main.ttf"}
MOTION = {"page": "reel/page.html", "duration": 4}
CAPTIONS = {"captions": [{"start": 0, "end": 2, "text": "A"}]}


class ExportCase(unittest.TestCase):
    """Runs the command with an engine that writes the size and the places of the texts instead of a film."""

    def setUp(self) -> None:
        self.enterContext(contextlib.chdir(self.enterContext(tempfile.TemporaryDirectory())))
        touch(Path("Main.ttf"), tiny_font("A"))
        self.write()
        self.sound = SoundLevels(-14.0, -2.0, None, ())
        self.enterContext(mock.patch.object(FfmpegProvider, "available", return_value=True))
        self.engine = self.replace(FfmpegProvider, "render", self.draw_film)
        self.resize = self.replace("reelskit.cli.export", "resize", self.make_small)
        self.cover = self.replace("reelskit.cli.cover", "draw", self.draw_cover)
        self.loudness = self.replace("reelskit.cli.loudness", "measure", lambda _: self.sound)
        self.replace("reelskit.cli.render", "has_sound", lambda _: True)
        self.replace("reelskit.cli.render", "unexpected_parts", lambda *_: [])
        self.replace("reelskit.cli.export", "require_ffmpeg", lambda: None)
        self.replace("reelskit.project.versions", "measure", self.read_facts)

    def replace(self, place: Any, name: str, function: Callable[..., object]) -> mock.Mock:
        if isinstance(place, str):
            return self.enterContext(mock.patch(f"{place}.{name}", side_effect=function))
        return self.enterContext(mock.patch.object(place, name, side_effect=function))

    def write(self, reel: dict[str, Any] | None = None, **changes: Any) -> None:
        touch(PROJECT / "data" / "reel.json", json.dumps(REEL | (reel or {})).encode())
        content = FILM | {"scenes": [scene(**{"end": 4} | changes)]}
        touch(PROJECT / "data" / "film.json", json.dumps(content).encode())

    def draw_film(self, spec: Any, _: Path, out: Path, size: Any, *__: Any) -> Path:
        with replacing(out) as film:
            film.write_text(f"{size.name} {spec.scenes[0].y}")
        return out

    def read_facts(self, film: Path, with_loudness: bool) -> FilmFacts:
        return FilmFacts("", film.stat().st_size, 4.0, None)

    def draw_page(self, _: Any, __: Path, out: Path, *, size: Any, **___: Any) -> Path:
        console.warning("for x: a text is too low")
        return touch(out, size.name.encode())

    def make_small(self, film: Path, out: Path, _: int, size: Any, __: Any) -> Path:
        return touch(out, f"{size.name} from {film.read_text()}".encode())

    def draw_cover(self, _: Path, second: float, picture: Path, settings: Settings) -> None:
        touch(picture, f"{second} {settings.size.name}".encode())

    def run_reels(self, *arguments: str, code: int = 0) -> str:
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            self.assertEqual(main(["export", str(PROJECT), *arguments]), code, output.getvalue())
        return output.getvalue()

    def files(self) -> dict[str, str]:
        return {file.relative_to(OUT).as_posix(): file.read_text() for file in OUT.rglob("*") if file.is_file()}


class FilesTests(ExportCase):
    def test_equal_pictures_are_rendered_once_and_a_smaller_one_is_encoded_again(self) -> None:
        self.write(y=900)
        output = self.run_reels("--platform", "x,instagram,tiktok")
        self.engine.assert_called_once()
        self.resize.assert_called_once()
        self.loudness.assert_called_once()
        films = {name: text for name, text in self.files().items() if name.endswith(".mp4")}
        self.assertEqual(films["instagram/reel.mp4"], films["tiktok/reel.mp4"])
        self.assertEqual(films["x/reel.mp4"], f"720p from {films['tiktok/reel.mp4']}")
        self.assertEqual(len(films), 3)
        self.assertTrue(output.endswith(f"[OK] 3 of 3 platforms are ready in {OUT}\n"))

    def test_text_in_another_place_needs_a_film_of_its_own(self) -> None:
        self.write(place="lower-third")
        output = self.run_reels("--platform", "instagram,tiktok,facebook", "--size", "720p")
        films = self.files()
        self.assertEqual(self.engine.call_count, len({films[f"{name}/reel.mp4"] for name in ("instagram", "tiktok")}))
        self.assertNotEqual(films["instagram/reel.mp4"], films["tiktok/reel.mp4"])
        self.assertIn("so 2 films are rendered.\n\nFilm 1 of 2: for instagram and facebook\n", output)

    def test_folder_gets_the_cover_the_captions_and_the_own_text_of_the_platform(self) -> None:
        touch(PROJECT / "data" / "captions.json", json.dumps(CAPTIONS).encode())
        touch(PROJECT / "publish.md", b"for all")
        touch(PROJECT / "publish.tiktok.md", b"for TikTok")
        self.write(end=2)
        self.run_reels("--platform", "tiktok,youtube,x")
        files = self.files()
        self.assertEqual(self.cover.call_count, 2)
        self.assertEqual((files["tiktok/publish.md"], files["x/publish.md"]), ("for TikTok", "for all"))
        self.assertEqual(files["x/captions.srt"], "1\n00:00:00,000 --> 00:00:02,000\nA\n")
        self.assertEqual((files["tiktok/cover.png"], files["x/cover.png"]), (f"{29 / 30} 1080p", f"{29 / 30} 720p"))
        self.assertEqual(len(files), 12)

    def test_saved_cover_is_used_until_a_moment_is_chosen(self) -> None:
        touch(OUT / "cover.png", b"by hand")
        self.assertNotIn("the cover", self.run_reels("--platform", "x"))
        self.assertEqual(self.files()["x/cover.png"], "by hand")
        self.run_reels("--platform", "x", "--cover-at", "3")
        self.assertEqual(self.files()["x/cover.png"], "3.0 720p")
        self.assertIn("9 s is outside the film", self.run_reels("--platform", "x", "--cover-at", "9", code=2))

    def test_old_cover_is_used_with_a_warning(self) -> None:
        touch(OUT / "cover.png", b"by hand")
        with mock.patch("reelskit.cli.export_files.changed_input", return_value=Path("film.json")):
            output = self.run_reels("--platform", "x")
        self.assertIn(f"[WARN] the cover {OUT / 'cover.png'} is older than film.json: look at it", output)
        self.assertEqual(self.files()["x/cover.png"], "by hand")

    def test_missing_texts_are_named_and_old_ones_stay(self) -> None:
        old = touch(OUT / "x" / "captions.srt", b"old")
        touch(PROJECT / "publish.tiktok.md", b"for TikTok")
        output = self.run_reels("--platform", "tiktok,x")
        self.assertIn("Note: the project has no captions, so there is no captions.srt.\n", output)
        self.assertIn(f"Note: no post text for x: write it to {PROJECT / 'publish.md'}.\n", output)
        self.assertIn(f"[WARN] an earlier export saved {old}, and the project has no such text", output)
        self.assertEqual(old.read_bytes(), b"old")
        self.assertRegex(output, r"\ntiktok .*  passed\nx .*  passed, 1 warning\n")

    def test_film_with_parameters_goes_to_the_folder_of_reels_toml(self) -> None:
        touch(Path("reels.toml"), b'output = "ready"')
        self.write(y=900, text="{name}{name}")
        film = PROJECT / "data" / "film.json"
        name = {"name": {"type": "text", "default": "A"}}
        touch(film, json.dumps(json.loads(film.read_text(encoding="utf-8")) | {"params": name}).encode())
        cover = touch(Path("ready") / "reel" / "cover.png", b"by hand")
        output = self.run_reels("--platform", "tiktok,x")
        self.assertEqual(self.engine.call_args.args[0].scenes[0].text, "AA")
        self.assertIn('Values: name = "A"\n', output)
        self.assertIn(f"platforms are ready in {cover.parent}\n", output)
        self.assertEqual((cover.parent / "x" / "cover.png").read_bytes(), b"by hand")
        self.assertFalse(OUT.exists())

    def test_other_shape_and_versions_keep_the_other_files(self) -> None:
        self.run_reels("--platform", "tiktok,x", "--size", "720p", "--keep")
        self.run_reels("--platform", "tiktok", "--ratio", "1:1")
        names = {name for name in self.files() if not name.startswith("x/")}
        own = {"tiktok/reel.mp4", "tiktok/cover.png", "tiktok/reel.1x1.mp4", "tiktok/cover.1x1.png"}
        self.assertEqual(names, own | {"reel-v01.mp4", "reel-v01.json"})
        options = json.loads((OUT / "reel-v01.json").read_text(encoding="utf-8"))["settings"]["options"]
        self.assertEqual(options, ["--size 720p", "--platform tiktok,x"])

    def test_animated_film_is_rendered_once_with_the_options_of_a_render(self) -> None:
        self.write(place="lower-third")
        touch(PROJECT / "data" / "motion.json", json.dumps(MOTION).encode())
        touch(PROJECT / "page.html")
        motion = self.replace("reelskit.motion.render", "render", self.draw_page)
        output = self.run_reels("--platform", "x,instagram,tiktok", "--workers", "2", "--quality", "master")
        motion.assert_called_once()
        self.assertEqual((motion.call_args.kwargs["workers"], motion.call_args.kwargs["quality"].name), (2, "master"))
        self.assertIn("so motion.json is rendered", output)
        self.assertEqual(self.files()["x/reel.mp4"], "720p from 1080p")
        self.assertRegex(output, r"\nx .* passed, 1 warning\ninstagram .* passed\ntiktok .* passed\n")

    def test_preview_of_the_loop_stays_out_of_the_folders(self) -> None:
        self.write({"loop": True}, y=900)
        smooth = Loop(Path("reel.mp4"), 1080, 1920, 30, 90, "smooth", "none")
        self.replace("reelskit.cli.loop", "check", lambda _: smooth)
        save = self.replace("reelskit.cli.loop", "save_preview", lambda _, preview: preview)
        self.run_reels("--platform", "tiktok,x")
        save.assert_called_once_with(smooth, OUT / "reel.loop.mp4")


class ResultTests(ExportCase):
    def exports(self, *arguments: str, code: int = 0) -> dict[str, Any]:
        content = json.loads(self.run_reels(*arguments, "--json", code=code))
        self.assertEqual(content["ok"], code == 0)
        self.assertNotIn("other", [message["code"] for message in content["messages"]])
        return {export["platform"]: export for export in content["data"]["exports"]}

    def test_failed_render_stops_only_the_platforms_that_need_it(self) -> None:
        self.write(place="lower-third")
        touch(OUT / "instagram" / "reel.mp4", b"old")

        def fail_once(*given: Any) -> Path:
            self.engine.side_effect = self.draw_film
            raise RuntimeError("ffmpeg failed: no space left")

        self.engine.side_effect = fail_once
        output = self.run_reels("--platform", "instagram,tiktok,facebook", "--size", "720p", code=1)
        self.assertIn("[FAIL] ffmpeg failed: no space left\n", output)
        self.assertRegex(output, r"\ninstagram .* failed: film \(the file is an older film\)\n")
        self.assertRegex(output, r"\ntiktok .* passed\nfacebook .* failed: film\n")
        self.assertIn(f"[FAIL] 1 of 3 platforms are ready in {OUT}, look at instagram, facebook\n", output)
        self.assertEqual(set(self.files()), {"instagram/reel.mp4", "tiktok/reel.mp4", "tiktok/cover.png"})

    def test_failed_step_belongs_to_its_platform(self) -> None:
        self.write(y=900)
        self.resize.side_effect = RuntimeError("ffmpeg failed: x")
        found = self.exports("--platform", "tiktok,x,youtube", code=1)
        self.assertEqual([export["made"] for export in found.values()], ["rendered", None, "copied"])
        self.assertEqual([export["ready"] for export in found.values()], [True, False, True])
        self.assertIsNone(found["x"]["cover"])
        self.cover.side_effect = OSError(28, "No space left on device")
        found = self.exports("--platform", "tiktok", code=1)
        self.assertEqual((found["tiktok"]["result"], found["tiktok"]["cover"]), ("failed: cover", None))

    def test_checks_that_stop_do_not_hide_the_new_film(self) -> None:
        self.loudness.side_effect = RuntimeError("ffmpeg failed: x")
        found = self.exports("--platform", "tiktok", code=1)["tiktok"]
        self.assertEqual((found["result"], found["made"], found["length_s"]), ("failed: checks", "rendered", 4.0))
        self.assertIsNone(found["loudness_lufs"])
        self.assertIn(" not measured  failed: checks\n", self.run_reels("--platform", "tiktok", code=1))

    def test_table_has_the_facts_of_every_platform(self) -> None:
        self.write({"platform": "instagram"}, y=900)
        self.assertRegex(
            self.run_reels(), r"\ninstagram  4\.0 s   1080 x 1920  0\.0 MB  -14\.0 LUFS  passed\n\[OK\] 1 of 1"
        )
        self.replace("reelskit.cli.render", "has_sound", lambda _: False)
        self.assertIn("  no sound  passed\n", self.run_reels())

    def test_wrong_loudness_and_a_large_file_are_failed_checks(self) -> None:
        self.write(y=900)
        self.sound = SoundLevels(-20.0, -9.0, None, ())
        found = self.exports("--platform", "tiktok,x", code=1)
        self.assertEqual({export["result"] for export in found.values()}, {"failed: loudness"})
        self.assertEqual({export["loudness_lufs"] for export in found.values()}, {-20.0})
        self.sound = SoundLevels(-14.0, -9.0, None, ())
        limit = "reelskit.cli.export.render.report_file_size"
        with mock.patch(limit, side_effect=lambda _, platform: int(platform.name == "x")):
            found = self.exports("--platform", "tiktok,x", code=1)
        self.assertEqual([found[name]["result"] for name in ("tiktok", "x")], ["passed", "failed: file size"])

    def test_every_message_has_a_code(self) -> None:
        self.write(place="lower-third")
        touch(OUT / "cover.png")
        touch(OUT / "x" / "captions.srt")
        blocked = touch(OUT / "threads")
        with mock.patch("reelskit.cli.export_files.changed_input", return_value=Path("film.json")):
            messages = json.loads(self.run_reels("--platform", "tiktok,x", "--json"))["messages"]
        found = {message["code"] for message in messages}
        self.assertLessEqual({"export.cover_outdated", "export.films", "export.film", "export.leftover"}, found)
        self.assertNotIn("other", found)
        messages = json.loads(self.run_reels("--platform", "threads", "--json", code=2))["messages"]
        self.assertEqual([message["code"] for message in messages], ["export.folder"])
        self.assertTrue(blocked.is_file())

    def test_warnings_stand_at_the_platforms_that_they_are_about(self) -> None:
        self.write(y=900)
        found = self.exports("--platform", "tiktok,facebook,snapchat", "--ratio", "4:5")
        warnings = {name: export["warnings"] for name, export in found.items()}
        self.assertEqual(warnings["tiktok"], [])
        self.assertEqual(warnings["facebook"], ["the film is 4:5, facebook asks for 9:16 for uploads through its API"])
        self.assertEqual(
            warnings["snapchat"], ["the film is 4 s long, snapchat needs at least 5 s for uploads through its API"]
        )

    def test_values_of_the_render_and_the_settings_of_every_platform(self) -> None:
        self.write(y=900)
        content = json.loads(self.run_reels("--platform", "tiktok,x", "--json"))
        self.assertEqual(content["data"]["settings"]["x"]["size"], "720p")
        self.assertEqual(set(content["data"]), {"project", "film_file", "settings", "exports"})
        first, second = content["data"]["exports"]
        self.assertEqual((first["made"], second["made"]), ("rendered", "encoded again"))
        self.assertEqual(second["details"]["loudness_lufs"], -14.0)
        for name in ("film", "cover"):
            self.assertIn(second[name], content["files"])


class RefusedTests(ExportCase):
    def test_wrong_use_stops_before_the_first_render(self) -> None:
        self.assertIn("--workers works only with motion.json", self.run_reels("--workers", "2", code=2))
        touch(PROJECT / "data" / "motion.json", json.dumps(MOTION).encode())
        self.assertIn("--provider works only with film.json", self.run_reels("--provider", "ffmpeg", code=2))
        self.engine.assert_not_called()

    def test_problem_of_the_project_names_its_platform(self) -> None:
        low = {"name": "title", "x": 130, "width": 820, "y": 250, "height": 200}
        self.write({"elements": [low]}, y=900)
        output = self.run_reels("--platform", "tiktok,instagram", code=2)
        self.assertIn("[FAIL] for instagram: title: top edge at 250 px", output)
        self.engine.assert_not_called()
        self.assertFalse(OUT.exists())


if __name__ == "__main__":
    unittest.main()
