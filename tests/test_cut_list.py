import contextlib
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from reelskit import standards
from reelskit.project.assets import AssetRecord, save_manifest
from reelskit.project.cut_list import EXAMPLE, Cut, clip_of, load, path_of, recording_of, save, sources, take_out
from reelskit.schema import SpecError
from support import touch

PART = {"file": "video/talk.mp4", "from": 1, "to": 2.5}


class CutListTests(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(contextlib.chdir(self.enterContext(tempfile.TemporaryDirectory())))
        self.project = Path("work", "projects", "żółw i lis")

    def write(self, content: object) -> None:
        touch(path_of(self.project), json.dumps(content).encode())

    def problems(self, *parts: dict[str, Any]) -> list[str]:
        self.write({"cuts": list(parts)})
        with self.assertRaises(SpecError) as caught:
            load(self.project)
        return caught.exception.problems

    def test_limits(self) -> None:
        self.assertEqual((standards.MIN_CUT_SPEED, standards.MAX_CUT_SPEED), (0.25, 4))
        self.assertEqual((standards.CUT_FADE_S, standards.MIN_CAPTION_PART_S), (0.01, 0.3))

    def test_parts_are_read_in_their_order(self) -> None:
        self.write({"cuts": [PART | {"speed": 1.5, "note": "żart"}, PART | {"from": 0}]})
        expected = (Cut("video/talk.mp4", 1, 2.5, 1.5, "żart"), Cut("video/talk.mp4", 0, 2.5))
        self.assertEqual(load(self.project), expected)

    def test_example_in_the_message_is_a_valid_list(self) -> None:
        with self.assertRaisesRegex(FileNotFoundError, "cuts.json, write there which parts of a recording stay"):
            load(self.project)
        self.write(json.loads(EXAMPLE))
        self.assertEqual(load(self.project), (Cut("video/talk.mp4", 0, 4.5),))

    def test_every_wrong_part_is_named(self) -> None:
        found = self.problems(
            PART | {"to": 1},
            PART | {"from": -1},
            PART | {"speed": 0.2},
            PART | {"speed": 4.1},
            PART | {"file": "../talk.mp4"},
            PART | {"file": "C:/talk.mp4"},
            PART | {"file": ""},
        )
        example = "file must be a path in the project, for example video/talk.mp4, not"
        self.assertEqual(
            found,
            [
                "cuts.json: cuts item 1: to must be after from (1 s), not 1",
                "cuts.json: cuts item 2: from must be 0 or more, not -1",
                "cuts.json: cuts item 3: speed must be from 0.25 to 4, not 0.2",
                "cuts.json: cuts item 4: speed must be from 0.25 to 4, not 4.1",
                f"cuts.json: cuts item 5: {example} '../talk.mp4'",
                f"cuts.json: cuts item 6: {example} 'C:/talk.mp4'",
                f"cuts.json: cuts item 7: {example} ''",
            ],
        )

    def test_wrong_types_and_names_are_named_as_in_the_file(self) -> None:
        found = self.problems({"file": "a.mp4", "form": 1, "to": "2"}, PART | {"to": float("nan")})
        self.assertEqual(
            found,
            [
                "cuts.json: cuts item 1: unknown field form, did you mean from?",
                "cuts.json: cuts item 1: missing fields: from",
                "cuts.json: cuts item 1: to must be a number",
                "cuts.json: cuts item 2: to must be a number",
            ],
        )
        self.assertEqual(self.problems(), ["cuts.json: cuts is empty, add at least one part of a recording"])

    def test_saved_list_has_one_part_in_a_line_and_is_read_back(self) -> None:
        cuts = [Cut("video\\talk żółty.mp4", 0.12345, 2, note="cięcie"), Cut("b.mp4", 1, 2.0006, 0.5)]
        self.assertIsNone(save(self.project, cuts))
        self.assertEqual(
            path_of(self.project).read_text("utf-8"),
            '{\n  "cuts": [\n'
            '    {"file": "video/talk żółty.mp4", "from": 0.123, "to": 2, "note": "cięcie"},\n'
            '    {"file": "b.mp4", "from": 1, "to": 2.001, "speed": 0.5}\n'
            "  ]\n}\n",
        )
        saved = load(self.project)
        self.assertEqual(saved[1], Cut("b.mp4", 1, 2.001, 0.5))
        self.assertIsNone(save(self.project, saved))

    def test_another_list_is_kept_and_a_broken_one_is_never_written(self) -> None:
        save(self.project, [Cut("a.mp4", 0, 1)])
        old = path_of(self.project).read_bytes()
        backup = save(self.project, [Cut("a.mp4", 0, 2)])
        assert backup is not None
        self.assertEqual((backup.name, backup.read_bytes()), ("cuts.backup-1.json", old))
        with self.assertRaisesRegex(ValueError, "cuts is empty"):
            save(self.project, [])
        with self.assertRaisesRegex(ValueError, "to must be after from"):
            save(self.project, [Cut("a.mp4", 1, 1.0001)])
        self.assertEqual(load(self.project), (Cut("a.mp4", 0, 2),))

    def test_moments_are_taken_out_of_every_part_that_shows_them(self) -> None:
        cuts = [Cut("a.mp4", 0, 10, 2, "talk"), Cut("b.mp4", 0, 10), Cut("a.mp4", 4.5, 6), Cut("a.mp4", 7, 7.5)]
        spans = {"a.mp4": [(0, 1), (3, 5), (6, 6.5), (9.9, float("inf"))]}
        a = [(1, 3), (5, 6), (6.5, 9.9)]
        expected = [*(Cut("a.mp4", start, end, 2, "talk") for start, end in a), cuts[1], Cut("a.mp4", 5, 6), cuts[3]]
        self.assertEqual(take_out(cuts, spans, 0.2), expected)
        self.assertEqual(take_out(expected, spans, 0.2), expected)

    def test_rest_that_is_too_short_goes_but_a_short_part_of_the_person_stays(self) -> None:
        cuts = [Cut("a.mp4", 1, 1.1), Cut("a.mp4", 1.8, 4), Cut("a.mp4", 2.1, 2.9)]
        self.assertEqual(take_out(cuts, {"a.mp4": [(2, 3)]}, 0.2), [cuts[0], Cut("a.mp4", 3, 4)])

    def test_recording_is_found_in_the_project_and_then_in_the_working_folder(self) -> None:
        shared = touch(Path("work/assets/video/shop.mp4"))
        own = touch(self.project / "video" / "talk.mp4")
        touch(Path("video/talk.mp4"))
        self.assertEqual(recording_of(self.project, "video/talk.mp4"), own)
        self.assertEqual(recording_of(self.project, "work\\assets\\video\\shop.mp4"), shared)
        self.assertIsNone(recording_of(self.project, "video"))

    def test_clip_stands_for_its_recordings(self) -> None:
        clip, talk = clip_of(self.project), touch(self.project / "video" / "talk.mp4")
        self.assertEqual(sources(clip), [clip])
        save(self.project, [Cut("video/talk.mp4", 0, 1), Cut("video/lost.mp4", 0, 1), Cut("video/talk.mp4", 2, 3)])
        self.assertEqual(sources(clip), [talk, talk.with_name("lost.mp4")])
        self.assertEqual(sources(talk), [talk])
        self.write({"cuts": []})
        self.assertEqual(sources(clip), [clip])

    def test_deleted_recording_keeps_its_place(self) -> None:
        shared, own = Path("work/assets/video/oven.mov"), self.project / "extra" / "talk.mp4"
        save(self.project, [Cut(shared.as_posix(), 0, 1), Cut("extra/talk.mp4", 0, 1), Cut("lost.mp4", 0, 1)])
        shared.parent.mkdir(parents=True)
        self.assertEqual(sources(clip_of(self.project)), [shared, own, self.project / "lost.mp4"])
        save_manifest(Path(), [AssetRecord("talk", "video", "extra/talk.mp4", "")])
        self.assertEqual(sources(clip_of(self.project))[1], Path("extra/talk.mp4"))


if __name__ == "__main__":
    unittest.main()
