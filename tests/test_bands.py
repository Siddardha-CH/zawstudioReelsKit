import unittest
from pathlib import Path
from unittest import mock

from reelskit.sound import bands
from reelskit.sound.bands import SILENT_DB, Bands, measure_bands


def printed(*moments: tuple[object, object, object]) -> bytes:
    """Return what ffmpeg prints for the levels of the three bands."""
    lines = []
    for index, levels in enumerate(moments):
        lines.append(f"frame:{index} pts:{index * 1600} pts_time:{index / 10}")
        lines += [f"lavfi.astats.{band}.RMS_level={level}" for band, level in enumerate(levels, start=1)]
    return "\n".join(lines).encode()


class BandTests(unittest.TestCase):
    def measure(self, output: bytes) -> Bands | None:
        with mock.patch.object(bands, "run_ffmpeg", return_value=output) as self.ffmpeg:
            return measure_bands(Path("talk ż.mp4"), 12.5, 20)

    def test_loud_and_quiet_moments_and_usual_low_tones(self) -> None:
        result = self.measure(printed(*((-60 + step, -40 - step % 3, -70) for step in range(0, 44, 4))))
        self.assertEqual(result, Bands(speech=-24, noise=-56, low=-41, deep=-70))
        command = self.ffmpeg.call_args.args
        self.assertEqual(command[:4], ("-ss", "12.500", "-t", "20.000"))

    def test_silence_has_a_level_that_can_be_compared(self) -> None:
        for level in ("-inf", "nan", "-120.5"):
            self.assertEqual(self.measure(printed((level, level, level))), Bands(*[SILENT_DB] * 4))

    def test_part_after_the_end_of_the_sound_has_no_levels(self) -> None:
        self.assertIsNone(self.measure(b""))


if __name__ == "__main__":
    unittest.main()
