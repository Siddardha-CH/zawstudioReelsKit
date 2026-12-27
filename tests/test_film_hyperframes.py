import json
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from reelskit import doctor
from reelskit.delivery.profiles import QUALITIES, SIZES
from reelskit.delivery.timing import Span
from reelskit.film import hyperframes
from reelskit.film.providers import require_provider
from reelskit.film.spec import FilmSpec
from reelskit.film.validation import validate_film
from reelskit.sound.loudness import Loudness
from support import ROOT, touch

FILM = {"duration_s": 4, "composition": "film/index.html"}


def film(**changes: Any) -> FilmSpec:
    return FilmSpec.from_dict(FILM | changes)


class SpecTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        touch(self.root / "film/index.html")

    def test_composition_and_length_are_enough(self) -> None:
        spec = film()
        self.assertEqual((spec.provider, spec.size), ("hyperframes", (1080, 1920)))
        self.assertEqual(validate_film(spec, self.root), [])

    def test_text_film_still_needs_its_own_fields(self) -> None:
        with self.assertRaisesRegex(ValueError, "missing fields: background, font, scenes, size"):
            FilmSpec.from_dict({"duration_s": 4})

    def test_every_wrong_pairing_is_explained(self) -> None:
        scene = {"start": 0, "end": 1, "text": "Hi"}
        text = {"size": [1080, 1920], "background": "#000000", "font": "film/index.html", "scenes": [scene]}
        for changes, expected in (
            ({"provider": "ffmpeg"}, "composition needs the provider 'hyperframes', not 'ffmpeg'"),
            ({"composition": "film/none.html"}, "missing composition: film/none.html"),
            ({"composition": "film"}, "missing composition: film"),
            ({"scenes": [scene], "logo": "logo.png"}, "scenes, logo: not used with a composition"),
            ({"voice": {"file": "a.wav"}, "music": {"file": "b.wav"}}, "voice, music: not used with a composition"),
            ({"duration_s": 1}, "film length must be from 3"),
            ({"composition": None, "provider": "hyperframes", **text}, "'hyperframes' needs a composition"),
        ):
            with self.subTest(expected=expected):
                problems = validate_film(film(**changes), self.root)
                self.assertEqual(len(problems), 1, problems)
                self.assertIn(expected, problems[0])


class CommandTests(unittest.TestCase):
    def command(self, name: str = "1080p", **changes: Any) -> list[str]:
        spec = film(**changes)
        size = SIZES[name].shaped(spec.ratio)
        return hyperframes.build_capture_command("hf", spec, Path.cwd(), Span(30, 60, 30), Path("raw.mp4"), size)

    def value(self, command: list[str], option: str) -> str:
        return command[command.index(option) + 1]

    def test_range_and_size_are_passed_on(self) -> None:
        command = self.command()
        self.assertEqual(Path(command[2]), Path.cwd() / "film")
        self.assertEqual((self.value(command, "--start"), self.value(command, "--end")), ("1.000000", "2.000000"))
        for size, preset in (("720p", "portrait"), ("1080p", "portrait"), ("4k", "portrait-4k")):
            self.assertEqual(self.value(self.command(size), "--resolution"), preset)

    def test_every_shape_has_the_preset_of_its_format(self) -> None:
        for size, preset in (([1080, 1080], "square"), ([1920, 1080], "landscape")):
            for name, ending in (("720p", ""), ("1080p", ""), ("4k", "-4k")):
                with self.subTest(preset, size=name):
                    self.assertEqual(self.value(self.command(name, size=size), "--resolution"), f"{preset}{ending}")
        self.assertNotIn("--resolution", self.command(size=[1080, 1350]))

    def test_hdr_clips_do_not_turn_the_film_into_hdr(self) -> None:
        self.assertIn("--sdr", self.command())

    def test_only_another_page_is_named(self) -> None:
        self.assertNotIn("--composition", self.command())
        self.assertEqual(self.value(self.command(composition="film/intro.html"), "--composition"), "intro.html")

    def test_snapshot_gets_the_exact_time_of_every_frame(self) -> None:
        for page, source in (("film/index.html", "film"), ("film/intro.html", "film/intro.html")):
            with self.subTest(page=page):
                spec = film(composition=page)
                command = hyperframes.build_snapshot_command("hf", spec, Path.cwd(), [0, 31, 45], Path("shots"))
                self.assertEqual((command[1], Path(command[2])), ("snapshot", Path.cwd() / source))
                self.assertEqual(self.value(command, "--at"), f"0.0,{31 / 30},1.5")
                self.assertIn("--no-end", command)


class ProgramTests(unittest.TestCase):
    def test_documentation_names_the_tested_version(self) -> None:
        self.assertIn(hyperframes.INSTALL, (ROOT / "docs/architecture/03-providers.md").read_text(encoding="utf-8"))

    def test_missing_program_gives_the_install_command(self) -> None:
        with (
            mock.patch("reelskit.film.providers.shutil.which", return_value=None),
            self.assertRaisesRegex(RuntimeError, "npm install -g hyperframes@"),
        ):
            require_provider("hyperframes")
        with mock.patch("reelskit.doctor.shutil.which", return_value=None):
            finding = doctor.check_hyperframes()
        self.assertEqual((finding.ok, finding.optional), (False, True))
        self.assertIn("npm install -g hyperframes@", finding.fix)

    def test_installed_program_that_fails_is_reported(self) -> None:
        for code, expected in ((0, "version 0.10.63 starts"), (1, "is installed but does not start")):
            answer = mock.Mock(returncode=code, stdout="0.10.63\n")
            with (
                mock.patch("reelskit.doctor.shutil.which", return_value="hf"),
                mock.patch("reelskit.doctor.subprocess.run", return_value=answer),
            ):
                self.assertEqual(doctor.check_hyperframes().message, expected)

    def test_program_runs_without_telemetry_and_its_error_is_shown(self) -> None:
        answer = mock.Mock(returncode=1, stderr="", stdout="Composition not found\n")
        with (
            mock.patch("reelskit.film.hyperframes.shutil.which", return_value="hf"),
            mock.patch("reelskit.film.hyperframes.subprocess.run", return_value=answer) as run,
            self.assertRaisesRegex(RuntimeError, "hyperframes failed: Composition not found"),
        ):
            hyperframes.render(film(), Path.cwd(), Path("out/film.mp4"), SIZES["1080p"], QUALITIES["draft"])
        self.assertEqual(run.call_args.kwargs["env"]["HYPERFRAMES_NO_TELEMETRY"], "1")

    def test_stills_are_the_files_that_the_snapshot_reports(self) -> None:
        report = {"ok": True, "frames": [{"path": "b.png", "time": 0}, {"path": "a.png", "time": 1}]}
        answer = mock.Mock(returncode=0, stdout=json.dumps(report))
        with (
            mock.patch("reelskit.film.hyperframes.shutil.which", return_value="hf"),
            mock.patch("reelskit.film.hyperframes.subprocess.run", return_value=answer) as run,
        ):
            files = hyperframes.stills(film(), Path.cwd(), [0, 30], Path("shots"))
        self.assertEqual(files, [Path("b.png"), Path("a.png")])
        for name in ("HYPERFRAMES_NO_TELEMETRY", "HYPERFRAMES_NO_WARM_CHECK"):
            self.assertEqual(run.call_args.kwargs["env"][name], "1")

    def test_only_the_reason_of_an_error_is_shown(self) -> None:
        report = "[INFO] Compiling\n[WARN] Slow font\n\n\N{BALLOT X}  Render failed\n\n   No page\n"
        long = f"No page. {'Hint. ' * 200}"
        reasons = {report: "Render failed\n\n   No page", "unknown option\n": "unknown option", "": "exit code 1"}
        reasons |= {
            f"\N{BALLOT X}  {long}": long[:600],
            f"{'at line 1. ' * 200}no page": f"{'at line 1. ' * 200}no page"[-600:],
        }
        for errors, expected in reasons.items():
            answer = mock.Mock(returncode=1, stderr=errors, stdout=None)
            with (
                self.subTest(expected=expected),
                mock.patch("reelskit.film.hyperframes.subprocess.run", return_value=answer),
                self.assertRaises(RuntimeError) as caught,
            ):
                hyperframes._run([], "hyperframes")
            self.assertEqual(str(caught.exception), f"hyperframes failed: {expected}")

    def test_composition_shorter_than_the_film_is_reported(self) -> None:
        with (
            mock.patch("reelskit.film.hyperframes._run", return_value="90\n"),
            self.assertRaisesRegex(RuntimeError, "ends at 3 s, but duration_s in film.json is 4"),
        ):
            hyperframes._require_length(Path("raw.mp4"), film(), Span(0, 120, 30))


class SoundTests(unittest.TestCase):
    def arguments(self, *, sound: bool = True, whole: bool = True, lufs: float = -20) -> str:
        with (
            mock.patch("reelskit.film.hyperframes.has_sound", return_value=sound),
            mock.patch("reelskit.film.hyperframes.analyse", return_value=Loudness(lufs, -3, 2, -30, 0)),
        ):
            return " ".join(hyperframes._sound(Path("raw.mp4"), film(), whole))

    def test_whole_film_is_levelled(self) -> None:
        self.assertIn("loudnorm=I=-14", self.arguments())

    def test_preview_and_silence_keep_their_volume(self) -> None:
        for arguments in (self.arguments(whole=False), self.arguments(lufs=float("-inf"))):
            self.assertIn("aac", arguments)
            self.assertNotIn("loudnorm", arguments)

    def test_film_without_sound_gets_no_track(self) -> None:
        self.assertEqual(self.arguments(sound=False), "")


if __name__ == "__main__":
    unittest.main()
