import contextlib
import importlib.util
import io
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from collections.abc import Collection, Sequence
from dataclasses import replace
from fractions import Fraction
from pathlib import Path
from typing import Any
from unittest import mock

from reelskit.agents.sync import RECORD_NAME, TARGETS
from reelskit.cli import speech as speech_options
from reelskit.cli.app import main
from reelskit.cli.codes import CATALOGUE, GENERAL, identify
from reelskit.delivery import picture_check, preview_image
from reelskit.delivery.footage import Clip, Footage
from reelskit.delivery.profiles import PLATFORMS
from reelskit.delivery.timing import Span
from reelskit.film import soundtrack
from reelskit.film.providers import FfmpegProvider, require_provider
from reelskit.film.spec import Audio
from reelskit.integrations.events import Event, EventLog
from reelskit.motion import safe_area
from reelskit.motion.camera import MotionError
from reelskit.motion.score import load_score
from reelskit.project import beats, sfx, workspace
from reelskit.project.results_owner import claim
from reelskit.project.timeline import Beats, Timeline
from reelskit.sound import meter, speech_filter, speech_model
from reelskit.sound.levels import Hit, Levels
from reelskit.sound.loudness import NoSoundTrackError
from reelskit.sound.words import SpokenWord, unknown_language
from support import ROOT, left_behind, scene, tiny_font, touch

HAS_NUMPY = importlib.util.find_spec("numpy") is not None
HAS_SOUND = HAS_NUMPY and importlib.util.find_spec("scipy") is not None
ROW = re.compile(r"^\| `([a-z_.]+)` \| (.+) \|$", re.MULTILINE)
PROJECT = Path("reel")
NO_FILTER = "this build of ffmpeg has no whisper filter"
FILM: dict[str, Any] = {
    "duration_s": 4,
    "fps": 30,
    "size": [1080, 1920],
    "background": "#000000",
    "font": "main.ttf",
    "scenes": [scene(size=90, y=900)],
}
MOTION = {"page": "reel/page.html", "duration": 4}
SENTENCES = (
    "Next steps: follow us",
    "Find the missing file in time",
    "Your goal must be a number",
    "a; b must be text",
)
QUOTED = (
    ("command.crashed", "unexpected error: ValueError: {}"),
    ("argument.unknown", "unrecognized arguments: {}"),
    ("argument.invalid", "argument --size: {}"),
    ("argument.invalid", "argument --size: invalid choice: '{}' (choose from 720p, 1080p, 4k)"),
    ("program.failed", "ffmpeg failed: {}"),
    ("program.failed", "ffmpeg failed: Stream map failed.\n[out#0/mp4 @ 0000021bfe9d7140] {}"),
    ("page.not_started", "the film page did not start: {}"),
    ("page.failed", "the film page failed at 1.5 s: {}"),
    ("page.not_captured", "the browser cannot capture 1.5 s of the film: {}"),
    ("file.system_error", "[Errno 13] Permission denied: {}"),
    ("score.failed", "film/score.py, line 3: ValueError: {}"),
    ("score.type", "motion.json: score must be a Python file with a compose() function, not {}"),
    ("cue.unknown", "no effect has the name '{}', so its cue at 1.2 s, 3 s is not heard, did you mean 'whoosh'?"),
    ("cue.outside", "the cue '{}' at 9.5 s comes after the end of the film (8 s)"),
    ("cue.not_read", "the cues of the film page were not read, so the picture is without them: {}"),
    ("name.unknown", "reel.json: unknown platform '{}'. Available: all, instagram, tiktok"),
    ("name.unknown", "~/reels.toml: unknown quality '{}'. Available: draft, standard, master"),
    ("speech.unknown_model", "unknown speech model: {}. Use one of: tiny, base, small, medium, large-v3"),
    ("speech.not_downloaded", "the speech model small was not downloaded: {}"),
    ("json.unknown_field", "reel.json: unknown fields: {}"),
    ("config.unknown_name", "reels.toml: unknown name {}, did you mean platform?"),
    ("config.unknown_name", "reels.toml: unknown name {}, it can be platform, quality"),
    (
        "config.secret",
        "reels.toml: a secret does not belong here, move {} to an environment variable, such as REELS_SERVICE_TOKEN",
    ),
    ("config.wrong_value", "reels.toml: output cannot start with {}, write ~/ for your user folder or the whole path"),
    (
        "config.output_folder",
        "reels.toml: output puts the results of {} between its own files, choose another folder",
    ),
    (
        "config.output_taken",
        "the results folder D:/films/offer belongs to {}, not to D:/school/offer: "
        "rename one of the two project folders, or choose another output in reels.toml",
    ),
    ("param.definition", "film.json: params: the name '{}' must start with a letter and have only the letters A to Z"),
    ("param.definition", "film.json: params: price: default must be a number such as 49 or 49.99, not '{}'"),
    ("param.unknown", "--set price: there is no parameter '{}', did you mean price?"),
    ("param.unknown", "film.json: scenes item 1: texts item 2: there is no parameter '{}', use one of: price"),
    ("param.unknown", "--set x: there is no parameter '{}', because the project has no motion.json or film.json yet"),
    ("param.repeated", "--set price: given more than once, keep one"),
    ("param.value", "--set price: must be a number such as 49 or 49.99, not '{}'"),
    ("param.value", "offer.json: price: must be true or false, not '{}'"),
    ("param.unknown", "offers.csv, row 1, column prise: there is no parameter '{}', did you mean price?"),
    ("param.value", "offers.csv, row 3, column price: must be a number such as 49 or 49.99, not '{}'"),
    ("table.columns", "offers.csv: there is no column '{}', use one of: file, price"),
    ("table.film_name", "offers.csv, row 3, column file: must have a letter or digit for the name of a film, not '{}'"),
    (
        "table.film_name",
        "offers.csv, row 3, column file: '{}' cannot be the name of a film, Windows keeps it for a device",
    ),
    ("table.film", "offers.csv, row 3: film.json: {}"),
    ("batch.not_saved", "the results were not saved: {}"),
    (
        "batch.other_table",
        "this folder belongs to another table: {} holds the films of a.csv, not of b.csv. Rename one",
    ),
    ("batch.folder", "the films need a folder with the name of the table: {}. Rename reel.mp4.csv"),
    ("film.color", "film.json: scenes item 1: invalid color: {}"),
    ("film.color", "film.json: scenes item 1: clip: invalid fill_end_color: {}"),
    ("clip.setting", "film.json: scenes item 1: clip: unknown fill '{}', use one of: blur, color, gradient, image"),
    ("composition.provider", "film.json: composition needs the provider 'hyperframes', not '{}'"),
    ("scene.time", "film.json: scenes item 1: scene '{}': start must be lower than end"),
    ("scene.name", "film.json: scenes 1 and 3 have the same name '{}', give each scene its own"),
    ("audio.role", "film.json: tracks item 2: role must be voice, music or effect, not '{}'"),
    ("audio.scene", "film.json: track 2: no scene has the name '{}', did you mean 'menu'?"),
    ("audio.scene", "film.json: track 2: no scene has the name 'mneu', the names are: {}"),
    ("captions.no_time", "caption 2, after 0:01.000: text without a time: '{}'"),
    ("assets.path", "asset path is not allowed: {}"),
    ("assets.path", "song: asset path is not allowed: {}"),
    ("assets.kind", "song: unknown kind '{}'"),
    ("chromium.broken", "Chromium is installed but does not start. Run: playwright install chromium\n{}"),
    ("program.failed", "ffmpeg cannot mix the voice with the music: {}"),
    ("file.unreadable", "cannot read film.mp4: {}"),
    ("page.allowed", "The film page may also read: {}"),
    ("page.not_allowed", "motion.json: allow_folders cannot open {}: there is no such folder where reels runs"),
    ("project.damaged", "the project my-film is damaged: {}"),
    ("project.not_recorded", "the result is not saved for `reels list`: {}"),
    (
        "clean.not_deleted",
        "Nothing is deleted yet. To delete what stopped commands left (1 folder, 5 B): `reels clean {} --yes`",
    ),
    ("clean.failed", "cannot delete work/projects/my-film/out/.reels-1a2b3c4d: {}"),
    ("clean.folder_missing", "no such folder: {}"),
    ("film.not_checked", "cannot check out/my-film.mp4: {}"),
    (
        "scene.text_height",
        "film.json: caption 3 '{}' is 9 px high, more than the frame, use fewer lines or a smaller size",
    ),
    (
        "scene.overlap",
        "film.json: scene 1 and caption 2 '{}': the texts overlap from 1 to 2 s, "
        "change y of the text or of the captions",
    ),
    (
        "margin.left",
        "film.json: caption 3 '{}': left edge at 100 px, minimum is 130 px, "
        "put a line break in its text or use a smaller size",
    ),
    ("clip.not_cut", "cannot cut shop.mp4 into pictures: {}"),
    ("clip.not_stabilized", 'cannot stabilize clip("shop.mp4"): {}'),
    ("clip.not_loaded", 'cannot load work/projects/my-film/film/.shop.mp4 of clip(".shop.mp4"): {}'),
    ("picture.look", "look at each of these parts in the film. To keep one, allow it in data/reel.json: {}"),
    ("picture.not_checked", "the film was not checked for black, frozen and silent parts: {}"),
    ("captions.format", "line 3: cannot read the time: '{}'"),
    (
        "captions.words",
        "captions.json: caption 1 (0:00.000 to 0:02.000): the word '{}' must start from 0:00.000 "
        "and before 0:02.000, not at 0:03.000",
    ),
    ("captions.result", "result: {}"),
    ("cuts.failed", "the cut of talk.mp4 at 3.5 s failed: {}"),
    (
        "cuts.wrong_value",
        "cuts.json: cuts item 1: file must be a path in the project, for example video/a.mp4, not '{}'",
    ),
    ("captions.unknown_fields", "captions.json has fields that this version does not know, they stay as they are: {}"),
    ("versions.left_out", "a version is left out: {}"),
    ("flashing.frames", "Frames of these moments (3): {}"),
    ("loop.not_checked", "the loop check stopped: {}"),
    ("loop.not_saved", "the loop check saved no preview: {}"),
    ("notes.several", "2 files with notes in work/projects/my-film/out, this is the newest: {}"),
    ("notes.other_project", 'the notes are about "{}" and not about my-film'),
    ("theme.skipped", "theme.json: skipped the type {}, which reels does not use: background.hero"),
    ("text.outside", '"{}" leaves the safe area by 30 px at 1.5 s: its left edge is at 100 px, the limit is 130 px'),
    ("text.not_checked", "the safe area was not checked: {}"),
)
NAMED = (
    ("file.missing", "{}: missing file music/song.wav"),
    ("cue.unused", "the sounds of cue() in the film page are not heard, write compose(cues) in {} to get them"),
    ("margin.left", "{}: left edge at 100 px, minimum is 130 px"),
    ("margin.right", "{}: right edge at 980.5 px, maximum is 950 px"),
    ("margin.top", "{}: top edge at -5 px, the apps cover everything above 288 px"),
    ("margin.bottom", "{}: bottom edge at 1800 px, tiktok covers everything below 1248 px"),
    ("element.size", "{}: y and height must be set together"),
    ("font.not_checked", "{} is damaged, so its characters were not checked"),
    ("footage.few_frames", "{}: saved as 60 fps, but shows about 30 new frames/s"),
    (
        "footage.changing_rate",
        "{}: its frame rate changes around 30 fps, so the render converts it to the fps of the film and keeps the "
        "sound in place",
    ),
    ("footage.hdr", "{} is HDR, it will be converted to the normal colors of the film"),
    ("footage.soft_crop", "{}: a full-screen vertical crop is enlarged 1.8 times and looks soft"),
    ("captions.encoding", "{} was read as Windows-1250. Check the special characters."),
    ("cuts.other_file", "{} is not a clip from `reels cut`, so it stays as it is. Choose another --out"),
    ("speech.no_words", "no words found in {}, check its sound, --language and --model"),
    ("speech.incomplete", "{} is not a complete speech model, it needs the files config.json, model.bin"),
    (
        "cuts.own_clip",
        "cuts.json names {}, the file that this command saves. Choose another --out, or another recording in the list",
    ),
    (
        "cuts.captions_kept",
        "{} was not changed, because no recording has captions of its own. If its times belong to a recording, "
        "copy it to video/talk.captions.json and cut again",
    ),
    (
        "cuts.captions_text",
        "{} has no word times. These captions lost a part of their time and keep their whole text, "
        "compare them with the clip: 2",
    ),
    ("assets.path", "{}: asset path is not allowed: ../song.wav"),
    ("assets.duplicate", "{}: duplicate id"),
    ("assets.kind", "{}: unknown kind 'melody'"),
    ("assets.license", "{}: missing license (required for music)"),
    ("assets.changed", "{}: SHA-256 does not match the manifest (was the file changed?)"),
    ("skills.header", "{}: the header is not closed with ---"),
    ("skills.name", "{}: name must match the folder"),
    ("skills.no_description", "{}: missing description"),
    ("skills.own_folder", "{} was not created by a sync, rename or remove it first"),
    ("clip.unreadable", "{} is damaged, not fully copied or not a video"),
    ("clip.missing", "film.json: scene 1: missing fill image: {} (put it in work/assets/photos)"),
    ("clip.fill_image", "cannot read the fill image {}, save it as PNG"),
    (
        "clip.weaker_stabilizer",
        "{}: stabilized, zoom 25%, strength 0.32 instead of 0.50, because more would cut off too much. "
        "Look at the clip in the film, a calmer recording gives a steadier picture",
    ),
    ("clip.stabilized", "{}: stabilized, zoom 8%"),
    ("stems.old_file", "{} is from an earlier render, so it does not belong to the new film. Delete it"),
    ("beats.none", "{}: no clear beat, the sound has no hits that stand out"),
    ("versions.film_missing", "{} is missing, --remove 3 deletes its description"),
    ("versions.film_changed", "{} is not the saved film any more, another program changed it"),
    ("versions.film_changed", "{} stays, because another program changed it. Delete it yourself"),
    (
        "versions.file_unread",
        "{} cannot be read, so nobody knows whether it is still the saved film. Close the program that uses it",
    ),
    ("versions.protected", "{} is a saved version, choose another --out"),
    ("flashing.found", "{} from 1.0 s to 2.0 s: 5 flashes in one second, the limit is 3"),
    ("flashing.passed", "{} passes: no large area flashes more than 3 times in one second"),
    ("loop.smooth", "loop of {}, picture: smooth, sound: none"),
    ("loop.jump", "loop of {}, picture: clear jump, sound: click at the join and jump in loudness"),
    (
        "loop.own_file",
        "{} is not a preview from `reels loop`, so it is not replaced. "
        "Rename it, or choose another file for the preview: reels loop my-film.mp4 --out <file>.mp4",
    ),
    ("review.newer_project", "{} is newer than my-film.mp4: render the film again if the client should see it"),
    ("review.too_long", "{} lasts 400 s, a review page holds up to 180 s"),
    ("notes.listed", "{}: 3 notes, in the order of the film"),
    ("theme.other_saved", "{} holds another theme, add --replace to overwrite it"),
    ("theme.unset_variable", "{}: --brand-accent has no value, add it to work/assets/brand/theme.json"),
    ("theme.near_color", "{}: #FF3B31 is almost the brand color #FF3B30 (accent), use that color"),
    (
        "theme.empty",
        "{}: no color, font, size or file with a $value found, export it in the Design Tokens (DTCG) format",
    ),
    ("assets.usage_unclear", "{} is not saved as UTF-8, so assets with special letters can look unused"),
    ("credits.file_not_found", "{}: cannot find 'shop.mp4'. If the film uses such a file, add its credit by hand"),
    ("credits.no_license", "{} has no license: write it in the `license` field of its entry in the manifest"),
    ("credits.incomplete", "{} needs its author for CC BY 4.0: write the name in the `author` field of its entry"),
    (
        "credits.license_terms",
        "{}: CC BY-NC 4.0 does not allow commercial use, such as an advert or a film for a client",
    ),
)
REEL = {"slug": "reel", "format": "9:16", "fps": "auto", "resolution": "auto", "duration_s": 4, "elements": []}


def unquoted(example: str) -> str:
    """Return the text of a Markdown code span. Two backticks and a space hold a text with backticks."""
    fence = "`` " if example.startswith("``") else "`"
    return example.removeprefix(fence).removesuffix(fence[::-1]).replace(r"\n", "\n")


def examples() -> list[tuple[str, str]]:
    """Return the codes of the docs with their messages."""
    text = (ROOT / "docs/architecture/08-ui-ux.md").read_text(encoding="utf-8")
    rows = ROW.findall(text.partition("### Message codes")[2])
    return [(code, unquoted(example)) for code, example in rows]


class CatalogueTests(unittest.TestCase):
    def test_docs_list_every_code_with_a_message_that_gets_it(self) -> None:
        rows = examples()
        self.assertEqual([code for code, _ in rows], [*(code for code, _ in CATALOGUE), GENERAL])
        for code, example in rows:
            with self.subTest(code):
                self.assertEqual(identify(example)[0], code)

    def test_codes_are_unique_and_name_their_area(self) -> None:
        codes = [code for code, _ in CATALOGUE]
        self.assertEqual(len(codes), len(set(codes)))
        for code in codes:
            self.assertRegex(code, r"^[a-z]+\.[a-z]+(_[a-z]+)*$")

    def test_message_names_the_file_that_the_command_wrote(self) -> None:
        for text, file in (
            ("rendered: work/projects/żółw/out/żółw.mp4", "work/projects/żółw/out/żółw.mp4"),
            ("copied the film of tiktok for x, without a new render: out/x/a: b.mp4", "out/x/a: b.mp4"),
            ("encoded the film of tiktok again for x, 720p (720 x 1280): out/x/reel.mp4", "out/x/reel.mp4"),
            (r"saved the cover, 1080p (1080 x 1920): C:\films\my cover.png", r"C:\films\my cover.png"),
            ("saved a sheet of 3 frames: out/frames.png", "out/frames.png"),
            ("2 captions imported to data/captions.json", "data/captions.json"),
            ("1 of 2 captions changed in data/captions.json, the old version is in old.json", "data/captions.json"),
            ("saved the picture of the sound, 1 place to check: out/wave.png", "out/wave.png"),
            ("saved the review page, 1.2 MB, film 540 x 960: out/reel.review.html", "out/reel.review.html"),
            ("saved the preview image, 1.20 MB (limit 5 MB), 480 x 853 px, 15 fps: out/reel.gif", "out/reel.gif"),
            ("8 beats and 2 first beats of bars saved in data/beats.json", "data/beats.json"),
            ("new times saved in data/film.json, the old file is film.json.bak1", "data/film.json"),
            ("clip of 3.2 s from 1 part saved: video/cut-01.mp4", "video/cut-01.mp4"),
            ("2 captions moved to the times of the clip: data/captions.json", "data/captions.json"),
            ("copy of the old captions saved: data/captions.backup-1.json", "data/captions.backup-1.json"),
            ("saved as version 2, the same film is in out/reel.mp4", "out/reel.mp4"),
            ("9 values imported to work/assets/brand/theme.json", "work/assets/brand/theme.json"),
            ("cannot replace out/film.mp4: close the program that has it open", None),
        ):
            with self.subTest(text):
                self.assertEqual(identify(text)[1], file)

    def test_choices_of_a_pattern_are_in_a_group(self) -> None:
        """The order of the patterns depends on their first and last character, so a loose ``|`` would mislead it."""
        for code, pattern in CATALOGUE:
            rest = re.sub(r"\\.|\[[^]]+\]", "", pattern)
            while (shorter := re.sub(r"\([^()]*\)", "", rest)) != rest:
                rest = shorter
            with self.subTest(code):
                self.assertNotRegex(rest, "[(|)]")


class UserTextTests(unittest.TestCase):
    """A text of the user or of another program must never choose the code of the message that holds it."""

    def assert_code(self, code: str, template: str, texts: Collection[str]) -> None:
        for text in texts:
            with self.subTest(code, text=text):
                self.assertEqual(identify(template.format(text))[0], code)

    def test_quoted_text_that_looks_like_another_message(self) -> None:
        texts = [*SENTENCES, *(example for _, example in examples())]
        texts += [f"a; {text}" for text in texts]
        for code, template in QUOTED:
            self.assert_code(code, template, texts)

    def test_names_that_look_like_the_start_of_another_message(self) -> None:
        """A name such as ``ffmpeg failed`` is left out: a message with any text after it cannot be told apart."""
        starts = [example.partition(": ")[0] for _, example in examples() if ": " in example]
        names = {"build failed", "score.py", *starts} - {template.partition(": {}")[0] for _, template in QUOTED}
        for code, template in NAMED:
            self.assert_code(code, template, names)


class RealMessagesTests(unittest.TestCase):
    """Runs the real commands and functions with broken input, so a changed message cannot lose its code."""

    def setUp(self) -> None:
        self.enterContext(contextlib.chdir(self.enterContext(tempfile.TemporaryDirectory())))
        touch(PROJECT / "page.html")
        touch(Path("main.ttf"), tiny_font("AB "))
        self.write(reel=REEL)

    def write(self, **files: object) -> None:
        """Write the JSON files of the project. Text is written as it is, None removes a file."""
        for name, content in files.items():
            path = PROJECT / "data" / f"{name}.json"
            if content is None:
                path.unlink(missing_ok=True)
            else:
                touch(path, (content if isinstance(content, str) else json.dumps(content)).encode())

    def codes(self, *arguments: str | Path) -> list[str]:
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(io.StringIO()):
            main([*map(str, arguments), "--json"])
        return [message["code"] for message in json.loads(output.getvalue())["messages"]]

    def assert_check(self, cases: Sequence[tuple[dict[str, object], Sequence[str]]]) -> None:
        for files, codes in cases:
            with self.subTest(codes=codes):
                self.write(**{"reel": REEL, "film": None, "motion": None, "captions": None} | files)
                self.assertEqual(self.codes("check", PROJECT), list(codes))

    def test_project_configuration(self) -> None:
        self.assert_check(
            (
                ({"film": FILM}, ["loudness.target", "project.valid"]),
                ({}, ["film.missing", "project.valid"]),
                ({"reel": None}, ["file.missing"]),
                ({"reel": "{"}, ["json.syntax"]),
                ({"reel": "[]"}, ["json.not_object"]),
                ({"reel": "{}"}, ["json.missing_field"]),
                ({"reel": REEL | {"format": "3:4", "fps": 29}}, ["setting.format", "setting.fps"]),
                ({"reel": REEL | {"platform": "vimeo", "quality": "best"}}, ["name.unknown", "name.unknown"]),
                ({"reel": REEL | {"resolution": "9k", "content": "x"}}, ["name.unknown", "name.unknown"]),
                ({"reel": REEL | {"duration_s": 500}}, ["setting.duration"]),
                ({"reel": REEL | {"target_lufs": 0}}, ["setting.loudness"]),
                ({"reel": REEL | {"target_lufs": "-16"}}, ["json.wrong_type"]),
                ({"reel": REEL | {"loudness_lufs": -16}}, ["setting.no_effect", "film.missing", "project.valid"]),
                ({"reel": REEL | {"slug": 1, "qualty": "draft"}}, ["json.unknown_field", "json.wrong_type"]),
                ({"reel": REEL | {"fsp": 1, "one": 2}}, ["json.unknown_field", "json.unknown_field"]),
            )
        )
        touch(PROJECT / "data" / "reel.json", '{"slug": "żółw"}'.encode("cp1250"))
        self.assertEqual(self.codes("check", PROJECT), ["json.encoding"])

    def test_defaults(self) -> None:
        for text, codes in (
            ("platform = tiktok", ["config.syntax"]),
            ("platfrom = 'tiktok'", ["config.unknown_name"]),
            ("other = 1", ["config.unknown_name"]),
            ("api_key = 'x'", ["config.secret"]),
            ("platform = 'vimeo'\nquality = 'best'", ["name.unknown", "name.unknown"]),
            ("workers = 0\nlanguage = 1\noutput = 1\nquality = 1", ["config.wrong_value"] * 4),
            ("output = '~nobody-here/films'", ["config.wrong_value"]),
        ):
            with self.subTest(text):
                touch(Path("reels.toml"), text.encode())
                self.assertEqual(self.codes("config"), codes)
        touch(Path("reels.toml"), "language = 'żółw'".encode("cp1250"))
        self.assertEqual(self.codes("config"), ["config.syntax"])
        touch(Path("reels.toml"), b"output = '.'")
        self.assertEqual(self.codes("config", PROJECT), ["config.output_folder"])
        touch(Path("reels.toml"), b"output = 'films'")
        touch(Path("shop/film/data/reel.json"))
        claim(Path("films") / PROJECT.name, Path("shop/film"))
        self.assertEqual(self.codes("versions", PROJECT), ["config.output_taken"])

    def test_cleaning(self) -> None:
        with mock.patch("tempfile.tempdir", str(Path("temp").absolute())):
            self.assertEqual(self.codes("clean", "none"), ["clean.folder_missing"])
            self.assertEqual(self.codes("clean"), ["clean.nothing"])
            left_behind(Path("temp"))
            self.assertEqual(self.codes("clean"), ["clean.not_deleted"])
            with mock.patch("reelskit.project.leftovers.remove", side_effect=PermissionError(13, "in use")):
                self.assertEqual(self.codes("clean", "--yes"), ["clean.failed"])
            self.assertEqual(self.codes("clean", "--yes"), ["clean.deleted"])

    def test_margins(self) -> None:
        wide = {"name": "wide", "x": 100, "width": 900}
        high = {"name": "high", "x": 200, "width": 100, "y": 100, "height": 1700}
        for platform in PLATFORMS:
            reel = REEL | {"platform": platform, "elements": [wide, high]}
            codes = ["margin.left", "margin.right", "margin.top", "margin.bottom"]
            self.assert_check([({"reel": reel}, codes)])
        half, negative = high | {"height": None}, wide | {"width": -5}
        self.assert_check([({"reel": REEL | {"elements": [half, negative]}}, ["element.size", "element.size"])])

    def test_texts_of_the_user_do_not_choose_the_code(self) -> None:
        for text in SENTENCES:
            with self.subTest(text):
                touch(Path("film.srt"), f"1\n00:00:00,000 --> 00:00:01,000\nA\n\n{text}\n".encode())
                self.assertEqual(self.codes("captions", PROJECT, "film.srt"), ["captions.no_time"])
                reversed_scene = FILM | {"scenes": [scene(size=90, y=900, start=2, text=text)]}
                self.assert_check([({"film": reversed_scene}, ["scene.time"])])
        names = ("usage", "removed", "build failed", "tests", "python", "missing file")
        elements = [{"name": name, "x": 200, "width": 800} for name in names]
        self.assert_check([({"reel": REEL | {"elements": elements}}, ["margin.right"] * len(names))])
        touch(workspace.ASSETS / "music" / "one.wav", b"1")
        self.assertIn("assets.scanned", self.codes("assets", "scan"))
        manifest = workspace.ASSETS / "manifest.json"
        entry = json.loads(manifest.read_text(encoding="utf-8"))["assets"][0]
        manifest.write_text(json.dumps({"assets": [entry | {"id": name} for name in names]}), encoding="utf-8")
        self.assertEqual(self.codes("assets", "verify"), ["assets.license"] * len(names))

    def test_every_problem_of_a_render_is_a_message(self) -> None:
        self.write(motion=MOTION | {"page": "reel/none; score.py.html", "duration": 200, "audio_lufs": 0})
        codes = ["platform.length", "setting.duration", "setting.loudness", "file.missing"]
        self.assertEqual(self.codes("render", PROJECT), codes)
        self.write(motion=MOTION | {"width": 720, "samples": 0})
        self.assertEqual(self.codes("render", PROJECT), ["setting.layout_size", "setting.motion_blur"])

    def test_animated_film(self) -> None:
        touch(Path("song.wav"))
        touch(Path("page.html"))
        self.assert_check(
            (
                ({"motion": MOTION, "film": FILM}, ["film.two_files", "project.valid"]),
                ({"motion": MOTION | {"duration": 6}}, ["film.length_differs", "project.valid"]),
                ({"motion": MOTION | {"page": "reel/none.html"}}, ["file.missing"]),
                ({"motion": MOTION | {"page": "page.html"}}, ["page.not_allowed"]),
                ({"motion": MOTION | {"allow_folders": ["none"]}}, ["page.not_allowed"]),
                ({"motion": MOTION | {"allow_network": ["example.com/a"]}}, ["page.network_address"]),
                ({"motion": MOTION | {"allow_network": ["https://a.com"]}}, ["page.allowed", "project.valid"]),
                ({"motion": MOTION | {"score": "song.wav"}}, ["score.type"]),
                ({"motion": MOTION | {"width": 720}}, ["setting.layout_size"]),
                ({"motion": MOTION | {"fps": 29, "duration": 1}}, ["setting.fps", "setting.duration"]),
                ({"motion": MOTION | {"fps": 0, "duration": 0}}, ["setting.duration", "setting.fps"]),
                ({"motion": MOTION | {"samples": 0, "shutter": 2}}, ["setting.motion_blur"] * 2),
                ({"motion": MOTION | {"audio_lufs": 0}}, ["setting.loudness"]),
                ({"motion": MOTION | {"audio_lufs": -16, "target_lufs": -16}}, ["setting.loudness"]),
            )
        )

    def test_parameters(self) -> None:
        price = {"type": "number", "default": 39, "min": 0}
        for rules in (
            {"type": "date"},
            {"default": -1},
            {"default": "39"},
            {"max": -1},
            {"max_length": 9},
            {"type": "text", "default": "", "min": None, "max_length": 0},
            {"type": "text", "default": ""},
        ):
            film = MOTION | {"params": {"price": price | rules}}
            self.assert_check([({"motion": film}, ["param.definition"])])
        self.assert_check(
            (
                ({"motion": MOTION | {"params": {"the price": price}}}, ["param.definition"]),
                ({"motion": MOTION | {"params": {"price": price, "Price": price}}}, ["param.definition"]),
                ({"motion": MOTION | {"params": {"price": {"type": "number"}}}}, ["json.missing_field"]),
                ({"film": FILM | {"params": {"price": price}}}, ["loudness.target", "project.valid"]),
                (
                    {"film": FILM | {"params": {"price": price}, "scenes": [scene(texts=[{"text": "{prise}"}])]}},
                    ["param.unknown"],
                ),
                (
                    {"film": {"duration_s": 4, "composition": "reel/page.html", "params": {"price": price}}},
                    ["composition.unused_fields"],
                ),
            )
        )
        self.write(motion=MOTION | {"params": {"price": price}}, film=None)
        touch(Path("offer.json"), b'{"price": true, "Prise: a": 1, "!": 1}')
        wrong = ["param.value", "param.unknown"]
        self.assertEqual(self.codes("check", PROJECT, "--params", "offer.json"), [*wrong, "param.unknown"])
        self.assertEqual(self.codes("render", PROJECT, "--set", "price=-1", "--set", "prise=1"), wrong)
        self.assertEqual(self.codes("render", PROJECT, "--set", "price=1", "--set", "price=2"), ["param.repeated"])
        self.write(motion=MOTION)
        self.assertEqual(self.codes("render", PROJECT, "--set", "price=49"), ["param.unknown"])

    def test_text_film(self) -> None:
        touch(Path("song.wav"))
        touch(Path("logo.png"))
        box = {"x": 0, "y": 0, "w": 2000, "h": 10, "color": "#ffffff"}
        logo = {"x": 900, "y": 300, "w": 400}
        self.assert_check(
            (
                ({"film": FILM | {"fps": 29}}, ["setting.fps"]),
                ({"film": FILM | {"size": [720, 1280]}}, ["setting.layout_size"]),
                ({"film": FILM | {"size": [720]}}, ["json.wrong_type"]),
                ({"film": FILM | {"audio_lufs": 0}}, ["setting.loudness"]),
                ({"film": FILM | {"target_lufs": 0}}, ["setting.loudness"]),
                ({"film": FILM | {"duration_s": 1}}, ["setting.duration", "scene.after_film"]),
                ({"film": FILM | {"scenes": []}}, ["film.no_scenes"]),
                ({"film": FILM | {"background": "red"}}, ["film.color"]),
                ({"film": FILM | {"font": "none.ttf"}}, ["font.missing"]),
                ({"film": FILM | {"logo": "none.png"}}, ["logo.missing"]),
                ({"film": FILM | {"audio": {"file": "none.wav"}}}, ["audio.missing"]),
                (
                    {"film": FILM | {"audio": {"file": "song.wav"}}},
                    ["audio.license", "loudness.target", "project.valid"],
                ),
                ({"film": FILM | {"audio": {"file": "song.wav", "volume": 2}}}, ["audio.volume"]),
                ({"film": FILM | {"audio": {"file": "song.wav", "start_s": -1}}}, ["audio.time"]),
                ({"film": FILM | {"audio": {"file": "song.wav", "fade_in_s": 9}}}, ["audio.fades"]),
                ({"film": FILM | {"provider": "none"}}, ["name.unknown"]),
                ({"film": FILM | {"provider": "hyperframes"}}, ["composition.missing"]),
                ({"film": FILM | {"composition": "reel/page.html"}}, ["composition.unused_fields"]),
                ({"film": {"duration_s": 4, "composition": "none.html"}}, ["composition.missing"]),
                (
                    {"film": {"duration_s": 4, "composition": "reel/page.html", "provider": "ffmpeg"}},
                    ["composition.provider"],
                ),
            )
        )
        for changes, code in (
            ({"start": 2}, "scene.time"),
            ({"text": " "}, "scene.empty"),
            ({"color": "red"}, "film.color"),
            ({"size": 9}, "scene.text_size"),
            ({"size": 1400, "text": "A\nB"}, "scene.text_height"),
            ({"y": 1900}, "scene.text_position"),
            ({"fade_s": 5}, "scene.fade"),
            ({"boxes": [box]}, "scene.box"),
            ({"boxes": [box | {"w": 0}]}, "scene.box"),
            ({"text": "Ż"}, "font.characters"),
            ({"logo": logo}, "logo.outside"),
            ({"logo": logo | {"w": 0}}, "logo.size"),
        ):
            film = FILM | {"logo": "logo.png", "scenes": [scene(size=90, y=900) | changes]}
            self.assert_check([({"film": film}, [code])])
        overlap = FILM | {"scenes": [scene(size=90, y=900), scene(size=90, y=910)]}
        self.assert_check([({"film": overlap}, ["scene.overlap", "loudness.target", "project.valid"])])
        self.write(film=FILM | {"scenes": [scene(logo=logo)]})
        self.assertEqual(self.codes("render", PROJECT), ["logo.missing", "logo.outside"])
        touch(Path("main.ttf"), b"not a font")
        self.assert_check([({"film": FILM}, ["font.not_checked", "loudness.target", "project.valid"])])

    def test_space_around_a_clip(self) -> None:
        clip = {"file": "none.mp4", "fit": "contain"}
        for fill, codes in (
            ({"fill": "image", "fill_image": "none.jpg"}, ["clip.missing", "clip.missing"]),
            ({"y": 1800}, ["clip.missing", "clip.place"]),
            ({"fit": "cover", "fill": "blur"}, ["clip.setting"]),
            ({"fill": "black"}, ["clip.setting"]),
            ({"fill": "blur", "fill_color": "#FF3B30"}, ["clip.setting"]),
            ({"fill_image": "none.jpg", "fill_color": "#FF3B30"}, ["clip.setting"]),
            ({"fill": "gradient"}, ["clip.setting"]),
            ({"fill": "image"}, ["clip.setting"]),
            ({"fill": "color", "fill_color": "red"}, ["film.color"]),
            ({"y": "top"}, ["json.wrong_type"]),
        ):
            self.assert_check([({"film": FILM | {"scenes": [scene(size=90, y=900, clip=clip | fill)]}}, codes)])

    def test_tracks(self) -> None:
        touch(Path("pop.wav"))
        self.enterContext(mock.patch("shutil.which", return_value="ffprobe"))
        length = self.enterContext(mock.patch("reelskit.film.soundtrack._length", return_value=1))
        effect = {"file": "pop.wav", "role": "effect", "at": 1}
        for changes, code in (
            ({"role": "sfx"}, "audio.role"),
            ({"at": -1}, "audio.start"),
            ({"at": 4}, "audio.start"),
            ({"scene": "end", "at": -1}, "audio.start"),
            ({"scene": "ent"}, "audio.scene"),
            ({"file": "none.wav"}, "audio.missing"),
            ({"volume": 0}, "audio.volume"),
            ({"fade_out_s": -1}, "audio.time"),
            ({"start_s": 1}, "audio.time"),
            ({"fade_out_s": 3.5}, "audio.fades"),
        ):
            film = FILM | {"scenes": [scene(size=90, y=900, name="end")], "tracks": [effect | changes]}
            self.assert_check([({"film": film}, [code])])
        self.assert_check(
            [({"film": FILM | {"tracks": [effect]}}, ["audio.license", "loudness.target", "project.valid"])]
        )
        late = FILM | {"tracks": [effect | {"at": 3.5}]}
        self.assert_check([({"film": late}, ["audio.cut", "audio.license", "loudness.target", "project.valid"])])
        same = [scene(size=90, y=900, name="end", start=start, end=start + 1) for start in range(2)]
        self.assert_check([({"film": FILM | {"scenes": same}}, ["scene.name"])])
        length.side_effect = ValueError("cannot read the length of pop.wav")
        self.assert_check([({"film": FILM | {"tracks": [effect]}}, ["audio.unreadable"])])
        with mock.patch("shutil.which", return_value=None):
            unchecked = ["audio.not_checked", "audio.license", "loudness.target", "project.valid"]
            self.assert_check([({"film": FILM | {"tracks": [effect]}}, unchecked)])

    def test_captions(self) -> None:
        self.assertEqual(self.codes("captions", "none"), ["project.missing"])
        self.assertEqual(self.codes("captions", PROJECT), ["captions.not_imported"])
        good = "1\n00:00:00,000 --> 00:00:02,000\nA B\n"
        for text, codes in (
            ("", ["captions.no_captions"]),
            ("1\n00:00 -> 00:02\nA\n", ["captions.no_time"]),
            (f"{good}2\n00:00:02,000 --> 00:00:03,000\nB\n", ["captions.no_empty_line"]),
            (f"{good}\n2\n00:00:02,000 --> 00:00:03,000\n", ["captions.no_text"]),
            (f"{good}\n2\n00:00:01,000 --> 00:00:03,000\nB\n", ["captions.overlap"]),
            (f"{good}\n2\n00:00:03,000 --> 00:00:09,000\nB\n", ["captions.after_film"]),
            ("1\n00:00:02,000 --> 00:00:01,000\nA\n", ["captions.reversed"]),
            (good.replace("A B", "A" * 90), ["captions.too_fast", "captions.imported"]),
            (good, ["captions.other_saved"]),
        ):
            with self.subTest(codes=codes):
                touch(Path("film.srt"), text.encode())
                self.assertEqual(self.codes("captions", PROJECT, "film.srt"), codes)
        touch(Path("film.srt"), good.replace("A B", "ż").encode("cp1250"))
        codes = ["captions.encoding", "cuts.captions_copy", "captions.imported"]
        self.assertEqual(self.codes("captions", PROJECT, "film.srt", "--replace"), codes)
        self.assertEqual(self.codes("captions", PROJECT), ["captions.valid"])
        long_word = {"text": "ż", "start": 0, "end": 9}
        wrong = {"captions": [{"start": 0, "end": 2, "text": "ż", "words": [long_word]}]}
        self.assert_check([({"film": FILM, "captions": wrong}, ["captions.words"])])
        early = {"captions": [{"start": -1, "end": 1, "text": "A"}]}
        self.assert_check([({"film": FILM, "captions": early}, ["captions.before_film"])])

    def test_captions_from_a_recording(self) -> None:
        self.write(reel=REEL, film=FILM)
        touch(Path("voice.wav"))
        words = [SpokenWord("AB", 0, 1)]
        for problem, options, codes in (
            ({"return_value": words}, (), ["speech.listening", "captions.imported"]),
            ({"return_value": []}, ("--replace",), ["speech.listening", "speech.no_words"]),
            ({"side_effect": unknown_language("xx")}, ("--replace",), ["speech.listening", "speech.language"]),
        ):
            here = mock.patch("reelskit.sound.speech_model.to_download", return_value=None)
            found = mock.patch("reelskit.cli.spoken_captions.find_words", **problem)
            with self.subTest(codes=codes), here, found:
                self.assertEqual(self.codes("captions", PROJECT, "--from-audio", "voice.wav", *options), codes)
        for refused, codes in (
            (["--model", "tiny"], ["argument.no_effect"]),
            (["--from-audio", "voice.wav", "--merge", "1"], ["argument.no_effect"]),
            (["--from-audio", "voice.wav"], ["captions.other_saved"]),
        ):
            with self.subTest(refused=refused):
                self.assertEqual(self.codes("captions", PROJECT, *refused), codes)

    def test_speech_models(self) -> None:
        self.enterContext(mock.patch.object(speech_model, "missing_packages", return_value=[]))
        self.enterContext(mock.patch.object(speech_model, "_snapshot", side_effect=FileNotFoundError("offline")))
        self.enterContext(mock.patch.object(speech_filter, "require_ffmpeg"))
        self.enterContext(mock.patch.object(speech_filter, "shortcoming", return_value=NO_FILTER))
        Path("half").mkdir()
        for use, code in (
            (lambda: speech_model.require("big"), "speech.unknown_model"),
            (lambda: speech_model.require("half"), "speech.incomplete"),
            (lambda: speech_model.require("tiny"), "speech.no_model"),
            (lambda: speech_model.download(speech_model.MODELS["tiny"]), "speech.not_downloaded"),
            (speech_filter.require, "speech.no_filter"),
        ):
            with self.subTest(code), self.assertRaises((ValueError, OSError, RuntimeError)) as caught:
                use()
            self.assertEqual(identify(str(caught.exception))[0], code)

    def test_download_of_a_speech_model(self) -> None:
        output = self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.enterContext(mock.patch.object(speech_model, "to_download", return_value=speech_model.MODELS["tiny"]))
        self.enterContext(mock.patch.object(speech_model, "download"))
        self.assertTrue(speech_options.prepare("tiny", agreed=True))
        with mock.patch("builtins.input", return_value="n"):
            self.assertFalse(speech_options.prepare("tiny", agreed=False))
        lines = [line.removeprefix("[OK] ") for line in output.getvalue().splitlines()]
        self.assertEqual([identify(line)[0] for line in lines], ["speech.downloaded", "speech.refused"])

    def test_assets(self) -> None:
        root = workspace.ASSETS
        touch(root / "music" / "one.wav", b"1")
        touch(root / "one.wav", b"2")
        codes = ["assets.wrong_folder", "assets.no_entry", "assets.scanned"]
        self.assertEqual(self.codes("assets", "scan"), codes)
        manifest = root / "manifest.json"
        entry = json.loads(manifest.read_text(encoding="utf-8"))["assets"][0]
        self.assertEqual(self.codes("assets", "verify"), ["assets.license"])
        (root / "music" / "one.wav").rename(root / "music" / "two.wav")
        self.assertIn("assets.moved", self.codes("assets", "scan"))
        (root / "music" / "two.wav").unlink()
        self.assertIn("file.removed", self.codes("assets", "scan"))
        licensed = entry | {"license": "CC0"}
        for content, code in (
            ([licensed], "file.missing"),
            ([licensed | {"path": "../one.wav"}], "assets.path"),
            ([licensed, licensed], "assets.duplicate"),
            ([licensed | {"kind": "melody"}], "assets.kind"),
            ([{}], "json.missing_field"),
            ([5], "json.wrong_type"),
            (5, "json.wrong_type"),
            ([licensed | {"tags": 1}], "json.wrong_type"),
        ):
            with self.subTest(code=code):
                manifest.write_text(json.dumps({"assets": content}), encoding="utf-8")
                self.assertIn(code, self.codes("assets", "verify"))
        manifest.write_text(json.dumps({"assets": [licensed]}), encoding="utf-8")
        self.assertIn("assets.not_found", self.codes("assets", "scan"))
        touch(root / "music" / "one.wav", b"changed")
        self.assertEqual(self.codes("assets", "verify"), ["assets.changed"])
        touch(root / "music" / "one.wav", b"1")
        self.assertEqual(self.codes("assets", "verify"), ["assets.valid"])

    def test_skills(self) -> None:
        self.assertEqual(self.codes("skills", "list"), ["skills.no_repository"])
        touch(Path("src/reelskit/cli.py"))
        for text, code in (
            ("name: demo", "skills.header"),
            ("---\nname: demo", "skills.header"),
            ("---\nname: other\ndescription: A\n---", "skills.name"),
            ("---\nname: demo\n---", "skills.no_description"),
            ("---\nname: demo\ndescription: A\n---", "skills.valid"),
        ):
            with self.subTest(text):
                touch(Path(".agents/skills/demo/SKILL.md"), text.encode())
                self.assertEqual(self.codes("skills", "list"), [code])
        self.assertEqual(self.codes("skills", "sync", "--agent", "none"), ["argument.invalid"])
        touch(Path(".agents/skills/other/SKILL.md"), b"---\nname: demo\n---")
        self.assertEqual(self.codes("skills", "sync"), ["skills.name", "skills.no_description"])
        shutil.rmtree(".agents/skills/other")
        for agent, folder in TARGETS.items():
            code = "skills.not_needed" if folder is None else "skills.copied"
            self.assertEqual(self.codes("skills", "sync", "--agent", agent), [code])
        folder = next(folder for folder in TARGETS.values() if folder is not None)
        touch(folder / RECORD_NAME)
        self.assertEqual(self.codes("skills", "sync"), ["skills.damaged_record"])
        (folder / RECORD_NAME).unlink()
        touch(folder / "demo" / "SKILL.md", b"own")
        self.assertEqual(self.codes("skills", "sync"), ["skills.own_folder"])

    def test_moments_files_and_options(self) -> None:
        self.write(motion=MOTION)
        touch(Path("folder.mp4/file"))
        out = PROJECT / "out" / "reel.mp4"
        for arguments, code in (
            (["render", "none"], "film.missing"),
            (["render", PROJECT, "--out", "film.mov"], "output.file_type"),
            (["render", PROJECT, "--out", "folder.mp4"], "output.folder"),
            (["render", PROJECT, "--provider", "ffmpeg"], "argument.no_effect"),
            (["render", PROJECT, "--fps", "29"], "argument.invalid"),
            (["render", PROJECT, "--workers", "0"], "argument.invalid"),
            (["render", PROJECT, "--s", "1"], "argument.invalid"),
            (["render", PROJECT, "--fast"], "argument.unknown"),
            (["render"], "argument.missing"),
            (["render", PROJECT, "--from", "3", "--to", "9"], "moment.outside"),
            (["render", PROJECT, "--from", "3", "--to", "3.001"], "moment.short"),
            (["render", PROJECT, "--from", "1", "--to", "2", "--out", out], "output.full_render"),
            (["cover", PROJECT, "--at", "99"], "moment.outside"),
            (["cover", PROJECT, "--at", "1", "--out", "cover.txt"], "output.file_type"),
            (["recommend", "none"], "project.missing"),
            (["loudness", "none.mp4"], "file.missing"),
            (["loudness", "none.mp4", "--target", "-3"], "argument.invalid"),
            (["init", "Wrong Name"], "project.slug"),
            (["init", "reel", "--projects-root", "."], "project.exists"),
            (["--help"], "command.help"),
        ):
            with self.subTest(arguments=arguments):
                self.assertEqual(self.codes(*arguments)[-1], code)
        self.write(motion=None, film=FILM)
        self.assertEqual(self.codes("frames", PROJECT, "--at", "9"), ["moment.outside"])
        self.assertEqual(self.codes("render", PROJECT, "--workers", "2")[-1], "argument.no_effect")

    def test_recommendation(self) -> None:
        soft = Clip("soft.mov", 640, 360, 60, 30, 1.0)
        phone = Clip("phone.mov", 1080, 1920, 60, 25, 24, 30, is_hdr=True)
        footage = Footage((soft, phone), ("footage/empty.mp4 is left out of the recommendation: the file is empty",))
        self.write(reel=REEL | {"platform": "instagram", "resolution": "4k"})
        with mock.patch("reelskit.delivery.settings.scan", return_value=footage):
            found = self.codes("recommend", PROJECT)
        self.assertNotIn(GENERAL, found)
        clips = {f"footage.{name}" for name in ("few_frames", "changing_rate", "hdr", "soft_crop", "skipped")}
        self.assertLessEqual(clips, set(found))
        self.assertLessEqual({"platform.width", "platform.bitrate", "recommend.reason", "recommend.choose"}, set(found))

    def test_limits_of_the_platforms(self) -> None:
        self.write(motion=MOTION, reel=REEL | {"format": "16:9", "platform": "snapchat"})
        self.assertEqual(self.codes("check", PROJECT), ["platform.length", "project.valid"])
        for platform, code in (("all", "platform.shared"), ("x", "platform.no_zones"), ("facebook", "platform.ratio")):
            with self.subTest(platform):
                found = self.codes("recommend", PROJECT, "--platform", platform)
                self.assertNotIn(GENERAL, found)
                self.assertIn(code, found)
        with mock.patch("reelskit.delivery.platform_limits.PLATFORM_MAX_AGE_DAYS", -999999):
            self.assertEqual(self.codes("profiles"), ["platform.outdated"] * len(PLATFORMS))

    def test_tools_and_services(self) -> None:
        touch(workspace.EVENTS, b"damaged\n")
        self.assertEqual(self.codes("events"), ["events.damaged"])
        for value, code in (("", "token.missing"), ("abc", "token.short")):
            with mock.patch.dict("os.environ", REELS_WEBHOOK_TOKEN=value):
                self.assertEqual(self.codes("webhook", "serve"), [code])
        found = [*self.codes("doctor"), *self.codes("ci", "--skip-tests")]
        self.assertNotIn(GENERAL, found)
        self.assertIn("doctor.engines", found)

    def test_scores_and_sounds(self) -> None:
        for content, code in (
            ("volume = 1", "score.no_compose"),
            ("def compose():\n    pass", "score.no_sound"),
            ("def compose():\n    return note()", "score.failed"),
            ("def compose(:", "score.failed"),
        ):
            touch(Path("score.py"), content.encode())
            with self.subTest(content), self.assertRaises(ValueError) as caught:
                load_score(Path("score.py"), "film/score.py").sound()
            self.assertEqual(identify(str(caught.exception))[0], code)
        silence = mock.patch("reelskit.film.soundtrack.analyse", return_value=mock.Mock(integrated=-math.inf))
        length = mock.patch("reelskit.film.soundtrack._length", return_value=30)
        with silence, length, self.assertRaises(ValueError) as caught:
            soundtrack.prepare(Audio("song.wav"), Path(), 4, -14)
        self.assertEqual(identify(str(caught.exception))[0], "audio.silent")
        with self.assertRaises(ValueError) as caught:
            soundtrack.cut(Audio("song.wav", start_s=9), 4, 4)
        self.assertEqual(identify(str(caught.exception))[0], "audio.time")

    def test_cues(self) -> None:
        page = "reelskit.motion.render.survey"
        motion = f"{PROJECT.as_posix()}/page.html"
        self.write(motion=MOTION | {"page": motion})
        self.enterContext(mock.patch("shutil.which", return_value="ffmpeg"))
        with mock.patch(page, return_value=()):
            self.assertEqual(self.codes("wave", PROJECT), ["wave.no_sound"])
        touch(PROJECT / "score.py", b"def compose(): return [0.1]")
        self.write(motion=MOTION | {"page": motion, "score": f"{PROJECT.as_posix()}/score.py"})
        with mock.patch(page, side_effect=MotionError("the film page did not start: bad scene")):
            self.assertEqual(self.codes("wave", PROJECT)[0], "cue.not_read")

    def test_list(self) -> None:
        self.assertEqual(self.codes("list"), ["project.none"])
        project = workspace.PROJECTS / "reel"
        touch(project / "data" / "reel.json", b"{")
        self.assertEqual(self.codes("list"), ["project.damaged"])
        elements = [{"name": "logo", "x": 0, "width": 100}]
        touch(project / "data" / "reel.json", json.dumps(REEL | {"elements": elements}).encode())
        self.codes("check", project)
        failure = {"folder": project.as_posix(), "reason": "engine error"}
        EventLog(workspace.EVENTS).append(Event("render_failed", "reel", failure))
        self.assertEqual(self.codes("list"), ["project.check_failed", "project.render_failed"])
        shutil.rmtree(project)
        self.codes("init", "other")
        self.assertEqual(self.codes("list", "--failed"), ["project.none", "project.not_checked"])

    @unittest.skipUnless(HAS_SOUND, "numpy and scipy are not installed")
    def test_beats(self) -> None:
        song = {"audio": {"file": "song.wav"}}
        scenes = {"scenes": [scene(end=1.9, size=90, y=900), scene(start=1.9, end=4, size=90, y=900)]}
        for name in ("song.wav", "other.wav"):
            touch(Path(name))
        self.write(film=FILM | scenes)
        self.assertEqual(self.codes("beats", "none"), ["project.missing"])
        self.assertEqual(self.codes("beats", PROJECT), ["beats.no_music"])
        self.assertEqual(self.codes("beats", PROJECT, "--yes"), ["argument.no_effect"])
        self.assertEqual(self.codes("beats", PROJECT, "--snap", "--limit", "0"), ["argument.invalid"])
        self.assertEqual(self.codes("check", PROJECT, "--beats"), ["loudness.target", "beats.missing"])
        self.write(film=FILM | scenes | song)
        found = beats.Found(beats.BeatFile("song.wav", 60, (1, 2, 3), (1,)), 0, beats.Music("song.wav"), 0.5, 1)
        with mock.patch("reelskit.project.beats.find", return_value=found):
            self.assertEqual(self.codes("beats", PROJECT), ["beats.music_short", "beats.bars_guessed", "beats.saved"])
        self.assertIn("beats.near", self.codes("check", PROJECT, "--beats"))
        self.assertEqual(self.codes("beats", PROJECT, "--snap"), ["beats.plan_only"])
        self.assertEqual(self.codes("beats", PROJECT, "--snap", "--yes"), ["beats.moved"])
        self.assertEqual(self.codes("beats", PROJECT, "--snap", "--yes"), ["beats.nothing_to_move"])
        self.write(film=FILM | scenes | {"audio": {"file": "other.wav"}})
        self.assertEqual(self.codes("beats", PROJECT, "--snap"), ["beats.other_music", "beats.plan_only"])
        self.write(film=FILM | scenes | {"tracks": [{"file": "song.wav", "role": "music", "at": 1}]})
        self.assertEqual(self.codes("beats", PROJECT, "--snap"), ["beats.other_music", "beats.plan_only"])
        self.write(film=None, motion=MOTION)
        self.assertEqual(self.codes("beats", PROJECT, "--snap"), ["beats.no_scenes"])

    def test_deep_check(self) -> None:
        self.write(film=FILM)
        self.assertEqual(self.codes("check", PROJECT, "--deep"), ["loudness.target", "text.no_page", "project.valid"])
        self.write(film=None, motion=MOTION)
        outside, inside = (safe_area.TextBox("/0", "Order today", left, 300, 800, 600) for left in (100, 200))
        many = [replace(outside, element=f"/{number}") for number in range(12)]
        for boxes, unread, codes in (
            ([inside], False, ["text.inside", "project.valid"]),
            ([outside], False, ["text.outside"]),
            (many, False, ["text.outside"] * 10 + ["text.more_outside"]),
            ([inside], True, ["text.not_measured", "text.inside", "project.valid"]),
            ([], False, ["text.not_measured", "project.valid"]),
        ):
            moments = [safe_area.Moment(second, tuple(boxes), unread=unread) for second in range(9)]
            with self.subTest(codes=codes), mock.patch("reelskit.cli.safe_area.survey", return_value=moments):
                self.assertEqual(self.codes("check", PROJECT, "--deep"), codes)

    def replace_ffmpeg(self) -> None:
        """The provider writes a film without a picture, and nothing measures it."""
        self.write(film=FILM)
        self.enterContext(mock.patch.object(FfmpegProvider, "available", return_value=True))
        engine = mock.patch.object(FfmpegProvider, "render", side_effect=lambda *given: touch(given[2]))
        self.enterContext(engine)
        self.enterContext(mock.patch("shutil.which", return_value=None))

    def test_parts_of_a_finished_film(self) -> None:
        self.replace_ffmpeg()
        part = picture_check.Part("frozen", 1, 2.5)
        for found, codes in (
            ([[]], ["picture.none"]),
            ([[part, part]], ["picture.part", "picture.part", "picture.look"]),
            (RuntimeError("ffmpeg failed: [mov @ 0x1] broken\n[in#0 @ 0x2] again"), ["picture.not_checked"]),
        ):
            with self.subTest(codes=codes), mock.patch("reelskit.cli.render.unexpected_parts", side_effect=found):
                expected = ["render.done", "render.file_size", *codes]
                self.assertEqual(self.codes("render", PROJECT, "--skip-loudness"), expected)
        preview = self.codes("render", PROJECT, "--from", "1", "--to", "2", "--skip-picture-check")
        self.assertEqual(preview, ["render.done", "render.preview"])

    def test_versions(self) -> None:
        self.replace_ffmpeg()
        render = ("render", PROJECT, "--skip-loudness", "--skip-picture-check")
        self.assertEqual(self.codes("versions", PROJECT), ["versions.none"])
        self.write(reel=REEL | {"keep_versions": True})
        self.assertIn("versions.draft_skipped", self.codes(*render, "--quality", "draft"))
        for _ in range(3):
            self.assertIn("versions.saved", self.codes(*render))
        self.assertEqual(self.codes(*render, "--keep", "--from", "1"), ["argument.no_effect"])
        out = PROJECT / "out"
        self.assertEqual(self.codes(*render, "--out", out / "reel-v01.mp4"), ["versions.protected"])
        (out / "reel-v01.mp4").unlink()
        touch(out / "reel-v02.mp4", b"changed")
        touch(out / "reel-v04.json", b"{")
        left_out = "versions.left_out"
        for options, codes in (
            ((), ["versions.film_missing", "versions.film_changed"]),
            (("--version", "7"), ["versions.film_missing", "versions.film_changed", "versions.no_number"]),
            (("--note", "A"), ["versions.film_missing", "versions.film_changed", "versions.note_saved"]),
            (("--yes",), ["argument.no_effect"]),
            (("--remove", "3"), ["argument.no_answer"]),
            (("--remove", "2", "--yes"), ["versions.film_changed", "versions.nothing_removed"]),
            (("--keep-last", "9", "--yes"), ["versions.nothing_removed"]),
            (("--remove", "3", "--yes"), ["versions.removed"]),
        ):
            with self.subTest(options=options), mock.patch("builtins.input", side_effect=AssertionError):
                expected = codes if options == ("--yes",) else [left_out, *codes]
                self.assertEqual(self.codes("versions", PROJECT, *options), expected)

    @unittest.skipUnless(HAS_NUMPY, "numpy is not installed")
    def test_flashing(self) -> None:
        from reelskit.delivery import flashing

        self.assertEqual(self.codes("flashing", PROJECT), ["film.not_rendered"])
        self.assertEqual(self.codes("flashing", PROJECT, "--yes"), ["argument.no_effect"])
        film = touch(PROJECT / "out" / "reel.mp4")
        copy = film.with_name("reel.mp4.softened.mp4")
        clip = Clip("reel.mp4", 720, 1280, 4, 30, None)
        parts = (
            flashing.Flashing(Span(60, 120, 60), 10, False, (60,)),
            flashing.Flashing(Span(180, 240, 60), 3.5, True, (180,), loops=True),
        )
        passing, failing = flashing.Check(film, clip, ()), flashing.Check(film, clip, parts)
        found = ["flashing.found", "flashing.found", "flashing.frames"]
        for checks, options, codes in (
            ([passing], (), ["flashing.passed"]),
            ([failing], (), [*found, "flashing.advice"]),
            ([failing], ("--soften",), [*found, "argument.no_answer"]),
            (
                [failing, passing],
                ("--soften", "--yes"),
                [*found, "flashing.writing", "flashing.passed", "flashing.advice"],
            ),
            (
                [failing, failing],
                ("--soften", "--yes"),
                [*found, "flashing.writing", "flashing.found", "flashing.found", "flashing.still"],
            ),
        ):
            with (
                self.subTest(codes=codes),
                mock.patch("builtins.input", side_effect=AssertionError),
                mock.patch.object(flashing, "measure", side_effect=checks),
                mock.patch.object(flashing, "save_frames", return_value=[film.with_name("frames") / "1.jpg"]),
                mock.patch.object(flashing, "soften", return_value=copy),
            ):
                end = [] if "argument.no_answer" in codes else ["flashing.disclaimer"]
                self.assertEqual(self.codes("flashing", PROJECT, *options), [*codes, *end])

    def test_wave(self) -> None:
        self.write(film=FILM)
        levels = Levels((-6.0,) * 100 + (-90.0,) * 60 + (-6.0,) * 240, (-6.0,) * 400)
        timeline = Timeline("reel", 4, levels, (Hit(2.2, 0.5),), "a finished film", (2,), "in film.json", {}, Beats())
        unknown = replace(timeline, changes=None, change_source="unknown, because reel.mp4 is missing", hits=())
        for found, codes in (
            (timeline, ["wave.place", "wave.place", "file.saved"]),
            (unknown, ["wave.no_changes", "wave.place", "file.saved"]),
        ):
            with (
                self.subTest(codes=codes),
                mock.patch("reelskit.cli.wave.read_timeline", return_value=found),
                mock.patch("reelskit.cli.wave.save_picture"),
            ):
                self.assertEqual(self.codes("wave", PROJECT), codes)
        self.assertEqual(self.codes("wave", PROJECT, "--out", "wave.jpg"), ["output.file_type"])

    def test_sfx(self) -> None:
        self.write(film=FILM)
        saved = sfx.SavedEffect("whoosh", 1, PROJECT / "assets/sfx/kit/whoosh-1.wav", 0.77, 0.53)
        self.assertEqual(self.codes("sfx", "add", "woosh", PROJECT), ["name.unknown"])
        self.assertEqual(self.codes("sfx", "add", "whoosh", "none"), ["project.missing"])
        with mock.patch("reelskit.project.sfx.add", return_value=saved):
            self.assertEqual(self.codes("sfx", "add", "whoosh", PROJECT), ["file.saved", "sfx.start", "sfx.film_line"])
        other = FileExistsError(
            "click-1.wav is another file and stays as it is, choose another --seed or rename that file"
        )
        with mock.patch("reelskit.project.sfx.add", side_effect=other):
            self.assertEqual(self.codes("sfx", "add", "click", PROJECT), ["sfx.other_file"])
        self.write(film=None, motion=MOTION)
        with mock.patch("reelskit.project.sfx.add", return_value=saved):
            self.assertIn("sfx.film_line", self.codes("sfx", "add", "whoosh", PROJECT))
        with mock.patch("shutil.which", return_value=None):
            self.assertEqual(self.codes("sfx", "play", "click"), ["sfx.no_player"])
        for code, codes in ((0, ["sfx.played"]), (1, ["program.failed"])):
            result = subprocess.CompletedProcess([], code, b"", b"no sound card")
            with (
                self.subTest(codes=codes),
                mock.patch("shutil.which", return_value="ffplay"),
                mock.patch("reelskit.project.sfx.write", return_value=saved),
                mock.patch("subprocess.run", return_value=result),
            ):
                self.assertEqual(self.codes("sfx", "play", "click"), codes)

    def test_preview_image(self) -> None:
        self.replace_ffmpeg()
        gif = preview_image.FORMATS["gif"]
        result = preview_image.Result(preview_image.Recipe(Fraction(15), 480, gif.details[0]), 1_200_000)

        def write(*given: Any) -> preview_image.Result:
            touch(given[-1])
            return result

        save = mock.patch("reelskit.cli.preview_image.save", side_effect=write)
        self.assertEqual(self.codes("preview-image", PROJECT, "--out", "reel.mp4"), ["output.file_type"])
        self.assertEqual(self.codes("preview-image", PROJECT, "--max-mb", "0"), ["argument.invalid"])
        with mock.patch("reelskit.cli.preview_image.find_encoder", return_value="gif"), save:
            self.assertEqual(self.codes("preview-image", PROJECT), ["image.source", "file.saved"])
            self.assertEqual(self.codes("preview-image", PROJECT, "--fps", "60"), ["image.setting"])
            self.assertEqual(self.codes("preview-image", PROJECT, "--from", "9"), ["moment.outside"])
        unknown = subprocess.CompletedProcess([], 0, b"Codec 'libwebp' is not recognized by FFmpeg.\n", b"")
        with mock.patch("shutil.which", return_value="ffmpeg"), mock.patch("subprocess.run", return_value=unknown):
            self.assertEqual(self.codes("preview-image", PROJECT, "--format", "webp"), ["image.no_encoder"])

    def test_review(self) -> None:
        self.write(film=FILM)
        self.assertEqual(self.codes("review", "none"), ["project.missing"])
        self.assertEqual(self.codes("review", PROJECT), ["film.not_rendered"])
        os.utime(touch(PROJECT / "out" / "reel.mp4"), (0, 0))
        with mock.patch("shutil.which", return_value=None):
            self.assertEqual(self.codes("review", PROJECT), ["program.missing"])
        for length, codes in (
            (4, ["review.newer_project", "file.saved", "review.send"]),
            (2, ["review.newer_project", "review.other_length", "file.saved", "review.send"]),
            (400, ["review.too_long"]),
        ):
            clip = Clip("reel.mp4", 1080, 1920, length, 30, None)
            with (
                self.subTest(codes=codes),
                mock.patch("shutil.which", return_value="ffmpeg"),
                mock.patch("reelskit.cli.review.probe", return_value=clip),
                mock.patch("reelskit.project.review.analyse", side_effect=NoSoundTrackError),
                mock.patch("reelskit.delivery.review_page.save", side_effect=lambda *given: touch(given[3])),
            ):
                self.assertEqual(self.codes("review", PROJECT), codes)

    def test_notes(self) -> None:
        self.assertEqual(self.codes("notes", PROJECT), ["notes.none"])
        text = "[OK] rendered: other.mp4"
        note = {"second": 1, "scene": 1, "scene_text": text, "text": text}
        content = {"version": 1, "project": text, "film": "0123456789ab", "kind": "scene", "notes": [note]}
        touch(PROJECT / "out" / "reel.mp4")
        for name in ("reel.notes.json", "reel.notes (1).json"):
            touch(PROJECT / "out" / name, json.dumps(content).encode())
        about = ["notes.other_project", "notes.other_version", "notes.listed", "notes.quotes"]
        self.assertEqual(self.codes("notes", PROJECT), ["notes.several", *about])
        touch(Path("notes.json"), json.dumps(content | {"version": 2}).encode())
        self.assertEqual(self.codes("notes", PROJECT, "notes.json"), ["notes.invalid_file"])

    def test_theme(self) -> None:
        self.assertEqual(self.codes("theme", "import", "none.json"), ["file.missing"])
        accent = {"$type": "color", "$value": "#FF3B30"}
        for content, codes in (
            ({}, ["theme.empty"]),
            ({"accent": accent | {"$value": "red"}}, ["theme.invalid_token"]),
            ({"accent": accent, "card": {"$type": "shadow", "$value": 1}}, ["theme.skipped", "theme.imported"]),
            ({"body": {"$type": "fontFamily", "$value": "Inter"}}, ["theme.other_saved"]),
        ):
            with self.subTest(codes=codes):
                touch(Path("theme.json"), json.dumps(content).encode())
                self.assertEqual(self.codes("theme", "import", "theme.json"), codes)
        codes = ["theme.no_file", "theme.imported"]
        self.assertEqual(self.codes("theme", "import", "theme.json", "--replace"), codes)
        touch(Path("theme.json"), json.dumps({"a": {"b": accent}, "a-b": accent | {"$value": "#000000"}}).encode())
        codes = ["theme.same_variable", "theme.imported"]
        self.assertEqual(self.codes("theme", "import", "theme.json", "--replace"), codes)
        self.write(motion=MOTION)
        touch(PROJECT / "page.html", b"<style>a { color: #FF3A30; fill: var(--brand-acent) }</style>")
        codes = ["theme.near_color", "theme.unset_variable", "theme.same_variable", "project.valid"]
        self.assertEqual(self.codes("check", PROJECT), codes)
        self.write(motion=None, film=FILM | {"background": "brand.none"})
        self.assertEqual(self.codes("check", PROJECT), ["theme.no_name"])
        shutil.rmtree(workspace.ASSETS)
        self.assertEqual(self.codes("check", PROJECT), ["theme.missing"])

    def test_credits(self) -> None:
        self.write(film=FILM | {"audio": {"file": "none.wav"}})
        touch(workspace.ASSETS / "music" / "one.wav", b"1")
        self.codes("assets", "scan")
        self.assertEqual(self.codes("credits", PROJECT), ["credits.file_not_found", "credits.no_license"])
        Path("main.ttf").unlink()
        codes = ["credits.file_not_found", "credits.file_not_found", "credits.no_files"]
        self.assertEqual(self.codes("credits", PROJECT), codes)
        song = (workspace.ASSETS / "music" / "one.wav").as_posix()
        self.write(film=None, motion=MOTION | {"score": song})
        manifest = workspace.ASSETS / "manifest.json"
        entry = json.loads(manifest.read_text(encoding="utf-8"))["assets"][0]
        for changes, codes in (
            ({}, ["credits.no_license"]),
            ({"license": "CC BY 4.0"}, ["credits.incomplete", "credits.incomplete"]),
            (
                {"license": "CC BY-NC 4.0", "author": "A"},
                ["credits.license_terms", "credits.incomplete", "credits.listed"],
            ),
            ({"license": "CC0", "source": "https://example.org"}, ["credits.listed"]),
        ):
            with self.subTest(codes=codes):
                manifest.write_text(json.dumps({"assets": [entry | changes]}), encoding="utf-8")
                self.assertCountEqual(self.codes("credits", PROJECT), codes)
        touch(Path(song), b"2")
        codes = ["credits.file_changed", "file.saved", "credits.listed"]
        self.assertEqual(self.codes("credits", PROJECT, "--out", "credits.txt"), codes)

    def test_asset_report(self) -> None:
        self.assertEqual(self.codes("assets", "report"), ["assets.none"])
        touch(workspace.ASSETS / "music" / "one.wav", b"1")
        codes = ["assets.no_projects", "assets.nothing_deleted", "assets.compared"]
        self.assertEqual(self.codes("assets", "report"), codes)
        self.assertEqual(self.codes("assets", "report", "--projects-root", "none"), ["assets.projects_folder"])
        touch(workspace.PROJECTS / "reel" / "page.html", "ż".encode("cp1250"))
        codes = ["assets.usage_unclear", "assets.nothing_deleted", "assets.compared"]
        self.assertEqual(self.codes("assets", "report"), codes)

    def test_caption_formats(self) -> None:
        self.write(film=FILM)
        for name, text, code in (
            ("voice.vtt", "WEBVTT\n\n00:00.000 --> 00:02.000\nA B\n\nlost words\n", "captions.format"),
            ("voice.vtt", "WEBVTT\n\n00:00.000 --> 00:02.000\nA B\n", "captions.imported"),
            ("voice.ass", "[Events]\nDialogue: 0\n", "captions.format"),
        ):
            with self.subTest(name=name, code=code):
                touch(Path(name), text.encode())
                self.assertEqual(self.codes("captions", PROJECT, name)[-1], code)
        words = [{"text": "B", "start": 0}]
        self.write(captions={"captions": [{"start": 0, "end": 2, "text": "A B", "words": words}]})
        self.assertEqual(self.codes("captions", PROJECT), ["captions.words"])

    def test_caption_changes(self) -> None:
        self.write(film=FILM)
        items = [{"start": second, "end": second + 0.3, "text": "AB AB AB"} for second in (0.5, 1.5, 2.5)]
        self.write(captions={"captions": items, "speaker": "A"})
        for options, codes in (
            (("--from", "1"), ["argument.no_effect"]),
            (("--shift", "9"), ["captions.after_film"] * 3 + ["captions.not_saved"]),
            (("--scale", "1"), ["captions.unchanged"]),
            (("--merge", "0.4", "--dry-run"), ["captions.still_short"] * 3 + ["captions.unchanged"]),
            (("--shift", "0.1", "--dry-run"), ["captions.result"] * 3 + ["captions.shown"]),
            (("--shift", "0.1"), ["captions.result"] * 3 + ["captions.changed"]),
        ):
            with self.subTest(options=options):
                expected = codes if codes == ["argument.no_effect"] else ["captions.unknown_fields", *codes]
                self.assertEqual(self.codes("captions", PROJECT, *options), expected)

    def test_loudness(self) -> None:
        touch(Path("film.mp4"))
        moments = tuple(meter.Moment(second, -14) for second in range(9))
        for found, codes in (
            ([meter.SoundLevels(-14, -3, 1.3, moments)], ["loudness.measured", "loudness.peak"]),
            ([meter.SoundLevels(-9, 0.4, None, ())], ["loudness.measured", "loudness.peak_high"]),
            (
                [meter.SoundLevels(-20, -2.4, 1.3, ())],
                ["loudness.measured", "loudness.peak", "loudness.limited"],
            ),
            (NoSoundTrackError("the file has no sound track: film.mp4"), ["loudness.no_sound"]),
        ):
            with self.subTest(codes=codes), mock.patch("reelskit.cli.loudness.measure", side_effect=found):
                self.assertEqual(self.codes("loudness", "film.mp4"), codes)
        step = "pts_time:0 lavfi.r128.M=-70 lavfi.r128.S=-70 lavfi.r128.I=-70 lavfi.r128.LRA=0\n"
        peak = "True peak:\n Peak: -70 dBFS"
        for values, summary, code in (
            ("", "", "loudness.no_result"),
            (step, peak, "loudness.too_short"),
            (step * 9, peak, "loudness.silent"),
        ):
            result = subprocess.CompletedProcess([], 0, values, summary)
            with self.subTest(code=code), mock.patch("reelskit.sound.meter.run_filters", return_value=result):
                self.assertEqual(self.codes("loudness", "film.mp4"), [code])

    def test_missing_programs(self) -> None:
        with mock.patch("shutil.which", return_value=None):
            for name in ("ffmpeg", "hyperframes"):
                with self.assertRaises(RuntimeError) as caught:
                    require_provider(name)
                self.assertEqual(identify(str(caught.exception))[0], "provider.unavailable")
            touch(Path("film.mp4"))
            self.assertEqual(self.codes("loudness", "film.mp4"), ["program.missing"])
        self.write(motion=MOTION)
        with mock.patch("importlib.util.find_spec", return_value=None):
            self.assertEqual(self.codes("render", PROJECT), ["packages.missing"])


if __name__ == "__main__":
    unittest.main()
