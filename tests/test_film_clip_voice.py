import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from reelskit.film import clip_voice
from reelskit.film.spec import FilmSpec
from support import film_spec, scene


def film(*volumes: float, **changes: Any) -> FilmSpec:
    """Make scenes of 2 s with a clip each."""
    scenes = [
        scene(start=2 * index, end=2 * index + 2, clip={"file": "talk.mp4", "volume": volume})
        for index, volume in enumerate(volumes)
    ]
    return film_spec(**{"duration_s": 2 * len(volumes), "scenes": scenes} | changes)


class LoudClipTests(unittest.TestCase):
    def loud(self, spec: FilmSpec, *pauses: tuple[float, float]) -> dict[int, int]:
        with mock.patch.object(clip_voice, "voice_pauses", return_value=pauses):
            return clip_voice.loud_clips(spec, Path())

    def test_clip_is_too_loud_only_while_the_voice_speaks(self) -> None:
        spec = film(1, 0.5, 0.33, 0, voice={"file": "voice.wav"})
        self.assertEqual(self.loud(spec), {1: 0, 2: 6})
        self.assertEqual(self.loud(spec, (-1, 1.5), (3.8, 9)), {1: 0, 2: 6})
        self.assertEqual(self.loud(spec, (-1, 1.8), (3.8, 9)), {2: 6})
        self.assertEqual(self.loud(spec, (-1, 0.9), (1.1, 9)), {})

    def test_the_quietest_voice_counts(self) -> None:
        voices = [{"file": "a.wav", "role": "voice", "at": at, "volume": volume} for at, volume in ((0, 1), (2, 0.5))]
        self.assertEqual(self.loud(film(0.25, 0.1, tracks=voices)), {1: 6})
        self.assertEqual(self.loud(film(1, tracks=voices[1:])), {1: -6})

    def test_film_without_a_voice_is_not_measured(self) -> None:
        with mock.patch.object(clip_voice, "voice_pauses") as pauses:
            self.assertEqual(clip_voice.loud_clips(film(1, audio={"file": "song.wav"}), Path()), {})
            self.assertEqual(clip_voice.loud_clips(film(0.1, voice={"file": "voice.wav"}), Path()), {})
        pauses.assert_not_called()


if __name__ == "__main__":
    unittest.main()
