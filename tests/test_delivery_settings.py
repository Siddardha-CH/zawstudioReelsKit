import contextlib
import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from typing import Any
from unittest import mock

from reelskit.delivery.encoding import video_arguments, video_filter
from reelskit.delivery.footage import Clip, Footage
from reelskit.delivery.profiles import PLATFORMS, QUALITIES, RATIOS, SIZES, VERTICAL
from reelskit.delivery.settings import Choice, Settings, own_ratio, problems, recommend, resolve, target_ratio
from reelskit.film import ffmpeg, hyperframes
from reelskit.film.spec import FilmSpec
from reelskit.motion import render as motion
from reelskit.motion.spec import MotionSpec
from reelskit.project.scaffold import scaffold
from support import film_spec, touch


class ProjectCase(unittest.TestCase):
    def setUp(self) -> None:
        self.project = scaffold(Path(self.enterContext(tempfile.TemporaryDirectory())), "reel")

    def write(self, name: str, **values: Any) -> None:
        path = self.project / "data" / name
        current = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        path.write_text(json.dumps(current | values), encoding="utf-8")

    def resolve(self, **choice: Any) -> Settings:
        return resolve(self.project, Choice(**choice))


class ResolveTests(ProjectCase):
    def test_each_source_wins_over_the_next_one(self) -> None:
        self.write("reel.json", content="sport")
        self.assertEqual((self.resolve().fps, self.resolve().fps_source), (60, "recommended"))
        self.write("reel.json", fps=50)
        self.assertEqual((self.resolve().fps, self.resolve().fps_source), (50, "set in reel.json"))
        self.write("motion.json", fps=30)
        self.assertEqual((self.resolve().fps, self.resolve().fps_source), (30, "set in motion.json"))
        self.assertEqual((self.resolve(fps=60).fps, self.resolve(fps=60).fps_source), (60, "your choice"))

    def test_quality_comes_from_the_option_the_project_or_the_defaults(self) -> None:
        self.enterContext(contextlib.chdir(self.enterContext(tempfile.TemporaryDirectory())))
        cases: tuple[tuple[str, dict[str, str], dict[str, str], str, str], ...] = (
            ("", {}, {}, "standard", "built-in value"),
            ('quality = "draft"', {}, {}, "draft", "set in reels.toml"),
            ('quality = "draft"', {"quality": "standard"}, {}, "standard", "set in reel.json"),
            ('quality = "draft"', {"quality": "standard"}, {"quality": "master"}, "master", "your choice"),
        )
        for defaults, reel, choice, quality, source in cases:
            with self.subTest(source):
                touch(Path("reels.toml"), defaults.encode())
                self.write("reel.json", **reel)
                settings = self.resolve(**choice)
                self.assertEqual((settings.quality.name, settings.quality_source), (quality, source))
                self.assertIn(f"{quality} quality ({source})", str(settings))

    def test_platform_of_the_defaults_counts_when_the_project_names_none(self) -> None:
        self.enterContext(contextlib.chdir(self.enterContext(tempfile.TemporaryDirectory())))
        touch(Path("reels.toml"), b'platform = "youtube"')
        self.assertEqual(self.resolve().platform.name, "all")
        path = self.project / "data" / "reel.json"
        reel = json.loads(path.read_text(encoding="utf-8"))
        del reel["platform"]
        path.write_text(json.dumps(reel), encoding="utf-8")
        self.assertEqual(self.resolve().platform.name, "youtube")

    def test_draft_is_small_unless_a_size_is_chosen(self) -> None:
        self.write("reel.json", resolution="4k")
        self.assertEqual(self.resolve().size.name, "4k")
        self.assertEqual(self.resolve(quality="draft").size.name, "720p")
        self.assertEqual(self.resolve(quality="draft", size="1080p").size.name, "1080p")

    def test_size_of_the_project_wins_over_a_draft_that_only_the_defaults_ask_for(self) -> None:
        self.enterContext(contextlib.chdir(self.enterContext(tempfile.TemporaryDirectory())))
        touch(Path("reels.toml"), b'quality = "draft"')
        cases: tuple[tuple[dict[str, str], dict[str, str], str, str], ...] = (
            ({}, {}, "720p", "draft"),
            ({"resolution": "4k"}, {}, "4k", "set in reel.json"),
            ({"resolution": "4k"}, {"size": "1080p"}, "1080p", "your choice"),
            ({"resolution": "4k"}, {"quality": "draft"}, "720p", "draft"),
            ({"resolution": "4k", "quality": "draft"}, {}, "720p", "draft"),
        )
        for reel, choice, size, source in cases:
            with self.subTest(reel=reel, choice=choice):
                self.write("reel.json", **reel)
                settings = self.resolve(**choice)
                self.assertEqual((settings.size.name, settings.size_source), (size, source))

    def test_footage_is_not_read_when_everything_is_set(self) -> None:
        touch(self.project / "video" / "broken.mp4")
        self.enterContext(mock.patch("reelskit.delivery.settings.scan", side_effect=RuntimeError("footage was read")))
        self.assertEqual(self.resolve(fps=30, size="1080p").fps, 30)
        self.assertEqual(self.resolve(fps=30, quality="draft").footage_warnings, ())
        for open_setting in ({"fps": 30}, {"size": "1080p"}, {}):
            with self.subTest(given=open_setting), self.assertRaisesRegex(RuntimeError, "footage was read"):
                self.resolve(**open_setting)

    def test_good_clips_decide_and_the_skipped_one_is_passed_on(self) -> None:
        footage = Footage((Clip("film.mov", 1920, 1080, 10, 24, 24),), ("video/broken.mp4 is left out",))
        self.enterContext(mock.patch("reelskit.delivery.settings.scan", return_value=footage))
        settings = self.resolve()
        self.assertEqual((settings.fps, settings.footage_warnings), (24, ("video/broken.mp4 is left out",)))

    def test_chosen_platform_wins_over_the_project_and_shares_the_analysis(self) -> None:
        self.write("reel.json", platform="youtube")
        look = mock.Mock(return_value=Footage((Clip("film.mov", 1920, 1080, 10, 24, 24),), ()))
        found = {name: resolve(self.project, Choice(platform=name), look=look) for name in ("x", "tiktok")}
        self.assertEqual([settings.platform.name for settings in found.values()], ["x", "tiktok"])
        self.assertEqual([settings.size.name for settings in found.values()], ["720p", "1080p"])
        self.assertEqual({settings.fps for settings in found.values()}, {24})
        look.assert_called_with(self.project / "video")
        self.assertEqual(self.resolve().platform.name, "youtube")
        self.write("reel.json", platform="radio")
        self.assertEqual(self.resolve(platform="x").platform.name, "x")

    def test_no_usable_clip_gives_the_recommendation_without_footage(self) -> None:
        without = recommend(self.project)
        self.enterContext(
            mock.patch("reelskit.delivery.settings.scan", return_value=Footage((), ("video/broken.mp4 is left out",)))
        )
        advice = recommend(self.project)
        self.assertEqual(replace(advice, footage_warnings=()), without)
        self.assertIn("the same as without footage", advice.footage_warnings[-1])

    def test_shape_comes_from_the_option_then_from_the_project(self) -> None:
        self.assertEqual((self.resolve().ratio, self.resolve().size), (VERTICAL, SIZES["1080p"]))
        self.write("reel.json", format="1:1")
        self.assertEqual((self.resolve().ratio.name, str(self.resolve().size)), ("1:1", "1080p (1080 x 1080)"))
        wide = self.resolve(ratio="16:9", size="720p")
        self.assertEqual((wide.ratio.name, str(wide.size)), ("16:9", "720p (1280 x 720)"))
        self.assertEqual(recommend(self.project).size.height, 1080)
        self.assertEqual(recommend(self.project, ratio=VERTICAL).size.height, 1920)

    def test_wrong_format_is_reported_and_counts_as_vertical(self) -> None:
        for wrong in ("3:4", 9, None, ["1:1"]):
            with self.subTest(wrong):
                self.assertEqual(problems({"format": wrong}), ["format must be one of: 9:16, 4:5, 1:1, 16:9"])
                self.assertEqual(own_ratio({"format": wrong}), VERTICAL)
        self.assertEqual((problems({}), own_ratio({})), ([], VERTICAL))
        self.assertEqual(target_ratio({"format": "3:4"}, "4:5"), RATIOS["4:5"])
        with self.assertRaisesRegex(ValueError, "unknown ratio '3:4'. Available: 9:16, 4:5, 1:1, 16:9"):
            target_ratio({}, "3:4")

    def test_unknown_values_are_refused(self) -> None:
        self.write("reel.json", platform="radio")
        with self.assertRaisesRegex(ValueError, "unknown platform 'radio'"):
            self.resolve()
        self.write("reel.json", platform="all", resolution="8k")
        with self.assertRaisesRegex(ValueError, "reel.json: unknown resolution '8k'"):
            self.resolve()


class EncodingTests(unittest.TestCase):
    def test_keyframes_follow_the_frame_rate(self) -> None:
        arguments = " ".join(video_arguments(60, SIZES["1080p"], QUALITIES["standard"]))
        for part in ("-crf 16", "-maxrate 25M -bufsize 50M", "-g 120", "-r 60"):
            self.assertIn(part, arguments)

    def test_keyframes_stand_two_seconds_apart_at_a_rate_with_a_fraction_too(self) -> None:
        arguments = " ".join(video_arguments(12.5, SIZES["1080p"], QUALITIES["draft"]))
        for part in ("-g 25 ", "-r 12.5"):
            self.assertIn(part, arguments)

    def test_picture_is_converted_to_bt709_and_tagged(self) -> None:
        for scaling, flags in (("", ""), ("lanczos", ":flags=lanczos")):
            with self.subTest(scaling=scaling):
                self.assertEqual(
                    video_filter(720, 1280, scaling),
                    f"scale=720:1280:out_color_matrix=bt709:out_range=tv{flags},format=yuv420p,"
                    "setparams=range=tv:colorspace=bt709:color_primaries=bt709:color_trc=bt709",
                )

    def test_every_engine_uses_the_shared_conversion(self) -> None:
        size, quality, out = SIZES["720p"], QUALITIES["draft"], self.enterContext(tempfile.TemporaryDirectory())
        root, film = Path(out), FilmSpec.from_dict({"duration_s": 4, "composition": "film/index.html"})
        commands = {"ffmpeg": ffmpeg.build_command(film_spec(), root / "a.mp4", size, quality)}

        def finish(command: list[str], *_: Any) -> None:
            touch(Path(command[-1]))

        with (
            mock.patch.multiple(hyperframes, _capture=mock.DEFAULT, _require_length=mock.DEFAULT, _sound=lambda *_: []),
            mock.patch.object(hyperframes, "_run", side_effect=finish) as run,
        ):
            hyperframes.render(film, root, root / "b.mp4", size, quality)
        commands["hyperframes"] = run.call_args.args[0]
        with (
            mock.patch.multiple(motion, _require_tools=mock.DEFAULT, read_cues=lambda *_: (), _capture=lambda *_: []),
            mock.patch.object(motion, "_run", side_effect=finish) as run,
        ):
            motion.render(
                MotionSpec(page="film/index.html", duration=2), root, root / "c.mp4", size=size, quality=quality
            )
        commands["motion"] = run.call_args.args[0]
        for engine, scaling in (("ffmpeg", ""), ("hyperframes", "lanczos"), ("motion", "")):
            with self.subTest(engine=engine):
                self.assertIn(video_filter(720, 1280, scaling), " ".join(commands[engine]))

    def test_sizes_over_the_platform_limits_are_reported(self) -> None:
        self.assertEqual(PLATFORMS["instagram"].conflicts(SIZES["1080p"]), [])
        self.assertEqual(len(PLATFORMS["instagram"].conflicts(SIZES["4k"])), 2)
        self.assertEqual(PLATFORMS["youtube"].conflicts(SIZES["4k"]), [])


if __name__ == "__main__":
    unittest.main()
