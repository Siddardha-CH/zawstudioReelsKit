import json
import tempfile
import unittest
from math import log10
from pathlib import Path
from typing import Any

from reelskit.film.spec import FilmSpec, Scene, load_spec
from reelskit.schema import SpecError
from support import FONT, film_spec, scene, touch


class FilmSpecTests(unittest.TestCase):
    def test_missing_fields_are_named(self) -> None:
        with self.assertRaisesRegex(ValueError, "background, font, scenes"):
            FilmSpec.from_dict({"duration_s": 5, "fps": 30, "size": [1080, 1920]})

    def test_unknown_scene_field_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "scenes item 1: unknown fields: speed"):
            film_spec(scenes=[scene(speed=2)])

    def test_scene_rejects_bad_times_and_colors(self) -> None:
        with self.assertRaises(ValueError):
            Scene(start=5, end=2, text="x")
        with self.assertRaises(ValueError):
            Scene(start=0, end=2, text="x", color="red")

    def test_wrong_times_name_the_scene_by_its_first_text(self) -> None:
        for texts in ({"text": "One"}, {"texts": [{"text": "One"}, {"text": "Two"}]}):
            with self.subTest(texts), self.assertRaisesRegex(ValueError, "scene 'One': start must be lower than end"):
                film_spec(scenes=[{"start": 2, "end": 1} | texts])

    def test_only_a_scene_with_a_clip_can_go_without_text(self) -> None:
        clip = {"file": "clip.mp4"}
        shown = film_spec(scenes=[{"start": 0, "end": 2, "clip": clip}]).scenes[0]
        self.assertEqual((shown.text, shown.lines, shown.blocks), ("", [], ()))
        empty: tuple[dict[str, Any], ...] = ({}, {"text": " \n"}, {"texts": []})
        for wrong in empty:
            with (
                self.subTest(wrong),
                self.assertRaisesRegex(ValueError, "text cannot be empty, only a scene with a clip can go without it"),
            ):
                film_spec(scenes=[{"start": 0, "end": 2} | wrong])
        with self.assertRaisesRegex(ValueError, "scene 'clip.mp4': start must be lower than end"):
            film_spec(scenes=[{"start": 2, "end": 1, "clip": clip}])
        with self.assertRaisesRegex(ValueError, "unknown align 'up'"):
            film_spec(scenes=[{"start": 0, "end": 2, "clip": clip, "align": "up"}])

    def test_wrong_clip_values_are_named(self) -> None:
        for field, value, message in (
            ("from_s", -1, "from_s cannot be negative"),
            ("fit", "fill", "fit must be cover or contain, not 'fill'"),
            ("volume", 1.1, "volume must be from 0"),
            ("volume", -0.1, "volume must be from 0"),
            ("speed", 2, "unknown fields: speed"),
        ):
            with self.subTest(field=field, value=value), self.assertRaisesRegex(ValueError, message):
                film_spec(scenes=[scene(clip={"file": "clip.mp4", field: value})])

    def test_loudest_sound_of_the_film_sets_its_loudness(self) -> None:
        for audio, volumes, loudest in (
            (None, (), 1),
            (None, (0, 0), 1),
            (None, (0, 0.2), 0.2),
            (0.5, (0,), 0.5),
            (0.1, (0.3, 0.2), 0.3),
            (0.5, (1,), 1),
        ):
            with self.subTest(audio=audio, volumes=volumes):
                scenes = [scene(clip={"file": "clip.mp4", "volume": volume}) for volume in volumes]
                own = {"audio": {"file": "song.mp3", "volume": audio}} if audio else {}
                spec = film_spec(scenes=[scene(), *scenes], **own)
                self.assertAlmostEqual(spec.expected_lufs, -14 + 20 * log10(loudest))

    def test_box_color_must_be_hex(self) -> None:
        with self.assertRaisesRegex(ValueError, "invalid box color"):
            film_spec(scenes=[scene(boxes=[{"x": 0, "y": 0, "w": 1, "h": 1, "color": "blue"}])])

    def test_main_and_scene_fonts_are_mapped_once(self) -> None:
        bold = scene(font="fonts/Bold.ttf")
        spec = film_spec(scenes=[bold, bold, scene()])
        self.assertEqual(spec.fonts, {FONT: "font0.ttf", "fonts/Bold.ttf": "font1.ttf"})
        texts = {"start": 0, "end": 2, "texts": [{"text": "A"}, {"text": "B", "font": "fonts/Bold.ttf"}]}
        self.assertEqual(film_spec(scenes=[texts]).fonts, spec.fonts)


class TextsTests(unittest.TestCase):
    def test_each_text_keeps_its_own_style_and_start(self) -> None:
        texts = [{"text": "A", "size": 40, "align": "left", "y": 300}, {"text": "B", "color": "#2563EB", "start": 2.5}]
        first, second = film_spec(scenes=[{"start": 2, "end": 5, "texts": texts}]).scenes[0].blocks
        self.assertEqual(
            (first.text, first.start, first.end, first.size, first.align, first.y), ("A", 2, 5, 40, "left", 300)
        )
        self.assertEqual(
            (second.text, second.start, second.end, second.size, second.color), ("B", 2.5, 5, 96, "#2563EB")
        )

    def test_texts_are_named_after_their_scene(self) -> None:
        several = {"start": 0, "end": 2, "texts": [{"text": "B"}, {"text": "C"}]}
        blocks = film_spec(scenes=[scene(), several]).blocks
        self.assertEqual(
            {name: block.text for name, block in blocks.items()},
            {"scene 1": "A", "scene 2, text 1": "B", "scene 2, text 2": "C"},
        )

    def test_wrong_texts_are_explained(self) -> None:
        time = "the time of the scene"
        for changes, message in (
            ({"text": "A"}, "text: not used with texts, each of the texts has its own"),
            ({"size": 40, "align": "left"}, "size, align: not used with texts, each of the texts has its own"),
            ({"texts": []}, "text cannot be empty"),
            ({"texts": [{"text": "A"}, {"text": ""}]}, "texts item 2: text cannot be empty"),
            ({"texts": [{"text": "A", "end": 1}]}, "texts item 1: unknown fields: end"),
            ({"texts": [{"text": "A", "color": "red"}]}, "text 1: invalid color: red"),
            (
                {"texts": [{"text": "A", "start": 0.5}]},
                f"text 1: start is 0.5, it must be from 1 s and before 4 s, {time}",
            ),
            (
                {"texts": [{"text": "A"}, {"text": "B", "start": 4}]},
                f"text 2: start is 4, it must be from 1 s and before 4 s, {time}",
            ),
        ):
            with self.subTest(message), self.assertRaises(SpecError) as caught:
                film_spec(scenes=[scene(), {"start": 1, "end": 4, "texts": [{"text": "A"}]} | changes])
            self.assertIn(f"scenes item 2: {message}", str(caught.exception))

    def test_every_text_grows_with_the_output_size(self) -> None:
        texts = [{"text": "A", "size": 40, "y": 300, "line_height": 1.5}, {"text": "B", "place": "top"}]
        spec = film_spec(scenes=[{"start": 0, "end": 2, "texts": texts}, scene()]).scaled(2)
        shown = [(block.size, block.top, block.line_height) for block in spec.blocks.values()]
        self.assertEqual(shown, [(80, 600, 1.5), (192, 576, 1.2), (192, 1720, 1.2)])


class PlaceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.data = Path(self.enterContext(tempfile.TemporaryDirectory()))
        film: dict[str, Any] = {"duration_s": 2, "fps": 30, "size": [1080, 1920], "background": "#000000", "font": FONT}
        places = [{"text": "A", "size": 100, "place": place} for place in ("top", "middle", "lower-third")]
        film["scenes"] = [{"start": 0, "end": 2, "texts": places}, places[2] | {"start": 0, "end": 2}]
        touch(self.data / "film.json", json.dumps(film).encode())

    def tops(self) -> list[int]:
        return [block.top for block in load_spec(self.data / "film.json").blocks.values()]

    def test_places_follow_the_platform_of_the_project(self) -> None:
        shared = [288, 708, 1128, 1128]
        self.assertEqual(self.tops(), shared)
        for reel, expected in (
            ({"platform": "tiktok"}, [240, 690, 1140, 1140]),
            ({"platform": "instagram"}, [269, 699, 1128, 1128]),
            ({"platform": "all"}, shared),
            ({}, shared),
            ({"platform": "cinema"}, shared),
            ({"platform": ["tiktok"]}, shared),
        ):
            with self.subTest(reel):
                touch(self.data / "reel.json", json.dumps(reel).encode())
                self.assertEqual(self.tops(), expected)

    def test_every_text_that_does_not_fit_in_its_place_is_named(self) -> None:
        tall = {"text": "\n".join("A" * 9), "size": 100, "place": "top"}
        times = {"start": 0, "end": 2}
        with self.assertRaises(SpecError) as caught:
            film_spec(scenes=[tall | times, times | {"texts": [{"text": "B"}, tall]}])
        advice = "use fewer lines, a smaller size or y instead of place"
        problem = f"the text is 1080 px high, but the apps leave only 960 px uncovered, {advice}"
        self.assertEqual(
            caught.exception.problems, [f"film.json: scene 1: {problem}", f"film.json: scene 2, text 2: {problem}"]
        )

    def test_volume_lowers_the_film_only_when_it_has_one_sound(self) -> None:
        quiet, full = {"file": "a.wav", "volume": 0.5}, {"file": "b.wav"}
        for sounds, expected in (
            ({}, -14),
            ({"audio": quiet}, -20.02),
            ({"voice": quiet}, -20.02),
            ({"music": quiet}, -20.02),
            ({"voice": full, "music": quiet}, -14),
            ({"voice": quiet, "music": full}, -14),
            ({"tracks": [quiet | {"role": "effect"}]}, -14),
            ({"audio": quiet, "tracks": [quiet | {"role": "effect"}]}, -14),
        ):
            with self.subTest(sounds=sounds):
                spec = film_spec(**sounds)
                self.assertEqual(spec.sounds.keys(), sounds.keys() - {"tracks"})
                self.assertAlmostEqual(spec.expected_lufs, expected, places=2)
                quieter = scene(clip={"file": "clip.mp4", "volume": 0.2})
                with_clip = film_spec(scenes=[quieter], **sounds).expected_lufs
                self.assertAlmostEqual(with_clip, expected if sounds else -27.98, places=2)

    def test_recordings_are_the_clips_and_every_sound(self) -> None:
        sounds = {name: {"file": f"{name}.mp4"} for name in ("audio", "voice", "music")}
        tracks = [{"file": "bell.wav", "role": "effect"}]
        spec = film_spec(scenes=[scene(), scene(clip={"file": "clip.mp4"})], tracks=tracks, **sounds)
        self.assertEqual(spec.recordings, ["clip.mp4", "audio.mp4", "voice.mp4", "music.mp4", "bell.wav"])

    def test_track_has_a_role_and_a_time(self) -> None:
        bell = {"file": "bell.wav", "role": "effect"}
        track = film_spec(tracks=[bell | {"at": 3.2, "volume": 0.6, "scene": "menu"}]).tracks[0]
        self.assertEqual((track.role, track.at, track.volume, track.scene), ("effect", 3.2, 0.6, "menu"))
        self.assertEqual(film_spec(tracks=[bell | {"at": -1, "scene": "menu"}]).tracks[0].at, -1)
        for changes, problem in (
            ({"role": "sfx"}, "role must be voice, music or effect, not 'sfx'"),
            ({"at": -1}, "at is -1, it must be 0 or more. Only a sound tied to a scene can start before it"),
            ({"volume": 0}, "volume must be above 0 and at most 1"),
            ({"start_s": -1}, "start_s, fade_in_s and fade_out_s cannot be negative"),
        ):
            with self.subTest(changes), self.assertRaises(SpecError) as caught:
                film_spec(tracks=[bell, bell | changes])
            self.assertEqual(caught.exception.problems, [f"film.json: tracks item 2: {problem}"])

    def test_picture_behind_a_clip_is_a_recording_too(self) -> None:
        clip = {"file": "clip.mp4", "fit": "contain", "fill": "image", "fill_image": "wall.jpg"}
        self.assertEqual(film_spec(scenes=[scene(clip=clip)]).recordings, ["clip.mp4", "wall.jpg"])


if __name__ == "__main__":
    unittest.main()
