import json
import subprocess
import unittest
from fractions import Fraction
from pathlib import Path
from typing import Any
from unittest import mock

from reelskit.delivery.recording import file_comment, file_tags, read_recording, same_shape, usual_rate
from reelskit.film.clips import Source

FILE = Path("talk.mp4")


def picture(**changes: Any) -> dict[str, Any]:
    usual = {"codec_type": "video", "width": 1920, "height": 1080, "avg_frame_rate": "30/1"}
    usual |= {"r_frame_rate": "30/1", "nb_frames": "90"}
    return usual | {"disposition": {"attached_pic": 0}} | changes


def sound(channels: int) -> dict[str, Any]:
    return {"codec_type": "audio", "channels": channels, "disposition": {"attached_pic": 0}}


class RecordingTests(unittest.TestCase):
    def answer(self, content: dict[str, Any], code: int = 0) -> mock.Mock:
        output = json.dumps(content).encode()
        run = mock.patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], code, output, b""))
        return self.enterContext(run)

    def read(self, *streams: dict[str, Any]) -> tuple[tuple[int, int], Fraction, int]:
        self.answer({"streams": list(streams), "format": {"format_name": "mov,mp4"}})
        source = Source(FILE, (1920, 1080), 3.0)
        with mock.patch("reelskit.delivery.recording.read_source", return_value=source):
            found = read_recording(FILE)
        self.assertEqual((found.file, found.duration), (FILE, 3))
        return found.size, found.rate, found.channels

    def test_size_rate_and_sound(self) -> None:
        self.assertEqual(self.read(sound(1), picture(), sound(2)), ((1920, 1080), 30, 1))
        self.assertEqual(self.read(picture(avg_frame_rate="0/0", r_frame_rate="0/0")), ((1920, 1080), 30, 0))

    def test_phone_held_upright_and_wide_pixels(self) -> None:
        for turn in (-90, 90, 270):
            self.assertEqual(self.read(picture(side_data_list=[{}, {"rotation": turn}]))[0], (1080, 1920))
        self.assertEqual(self.read(picture(side_data_list=[{"rotation": 180}]))[0], (1920, 1080))
        self.assertEqual(self.read(picture(width=1440, sample_aspect_ratio="4:3"))[0], (1920, 1080))
        self.assertEqual(self.read(picture(sample_aspect_ratio="0:1"))[0], (1920, 1080))

    def test_cover_picture_is_not_the_video(self) -> None:
        cover = picture(width=600, height=600, disposition={"attached_pic": 1})
        self.assertEqual(self.read(cover, picture())[0], (1920, 1080))

    def test_changing_rate_of_a_phone_becomes_a_usual_one(self) -> None:
        for measured, rate in (
            (Fraction(30000, 1001), Fraction(30000, 1001)),
            (Fraction(2991, 100), Fraction(30000, 1001)),
            (Fraction(5984, 100), Fraction(60000, 1001)),
            (Fraction(27), Fraction(30000, 1001)),
            (Fraction(15), Fraction(24000, 1001)),
            (Fraction(240), Fraction(60)),
            (Fraction(0), Fraction(30)),
        ):
            with self.subTest(measured=measured):
                self.assertEqual(usual_rate(measured), rate)

    def test_pauses_do_not_lower_the_rate_of_a_recording(self) -> None:
        with mock.patch("reelskit.delivery.recording.changing_rate", side_effect=[59.94, None]) as changing:
            for rate in (Fraction(60000, 1001), Fraction(50)):
                self.assertEqual(self.read(picture(avg_frame_rate="40/1"))[1], rate)
        self.assertEqual(changing.call_args.args, (FILE, picture(avg_frame_rate="40/1"), "mov,mp4"))

    def test_comment_of_a_file(self) -> None:
        self.answer({"format": {"tags": {"comment": "mine", "description": "cut list 1"}}})
        self.assertEqual(file_comment(FILE), "mine")
        self.assertEqual(file_tags(FILE)["description"], "cut list 1")
        self.answer({"format": {}})
        self.assertEqual(file_comment(FILE), "")
        self.answer({}, code=1)
        self.assertEqual(file_comment(FILE), "")

    def test_shapes_may_differ_by_a_rounded_pixel(self) -> None:
        self.assertTrue(same_shape([(1080, 1920), (720, 1280), (406, 720)], 0.01))
        self.assertFalse(same_shape([(1080, 1920), (1080, 1350)], 0.01))


if __name__ == "__main__":
    unittest.main()
