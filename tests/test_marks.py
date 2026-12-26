import math
import unittest

from reelskit import standards
from reelskit.project.marks import find_marks, hit_marks
from reelskit.sound.levels import Hit, Levels, find_hits


def reasons(hits: dict[float, float], changes: list[float], fps: int = 30) -> list[str]:
    """Compare hits, written as time and strength, with scene changes."""
    return [str(mark) for mark in hit_marks([Hit(*hit) for hit in hits.items()], changes, fps)]


class HitMarkTests(unittest.TestCase):
    def test_limits_have_the_agreed_values(self) -> None:
        self.assertEqual(standards.HIT_TOLERANCE_FRAMES, 2)
        self.assertEqual(standards.HIT_WINDOW_S, 0.35)

    def test_hit_moved_by_a_fifth_of_a_second_is_marked(self) -> None:
        late = "0:04.000 to 0:04.200: hit 0.20 s (6 frames) after the scene change"
        self.assertEqual(reasons({4.2: 0.3}, [2, 4]), [late])
        early = "0:03.800 to 0:04.000: hit 0.20 s (6 frames) before the scene change"
        self.assertEqual(reasons({3.8: 0.3}, [2, 4]), [early])

    def test_hit_within_two_frames_is_right(self) -> None:
        self.assertEqual(reasons({2: 0.3, 4.06: 0.3, 5.94: 0.3}, [2, 4, 6]), [])

    def test_two_frames_are_shorter_at_a_higher_rate(self) -> None:
        self.assertEqual(reasons({4.07: 0.3}, [4]), [])
        (mark,) = reasons({4.07: 0.3}, [4], fps=60)
        self.assertIn("0.07 s (4 frames)", mark)

    def test_hit_in_the_middle_of_a_scene_is_not_marked(self) -> None:
        self.assertEqual(reasons({3: 0.9, 3.6: 0.9, 4.4: 0.9}, [2, 4]), [])

    def test_only_the_strongest_hit_of_a_scene_change_is_marked(self) -> None:
        (mark,) = reasons({3.75: 0.1, 4.15: 0.3, 4.3: 0.2}, [4])
        self.assertIn("0:04.150", mark)

    def test_other_hits_are_right_when_one_lands_on_the_change(self) -> None:
        self.assertEqual(reasons({4: 0.2, 4.25: 0.3}, [4]), [])

    def test_weak_noise_on_the_change_does_not_hide_a_moved_hit(self) -> None:
        self.assertEqual(len(reasons({4: 0.05, 4.2: 0.3}, [4])), 1)

    def test_hit_between_two_changes_belongs_to_the_nearer_one(self) -> None:
        (mark,) = reasons({4.0: 0.3, 4.3: 0.3}, [4, 4.5])
        self.assertIn("0:04.300 to 0:04.500", mark)

    def test_no_scene_changes_give_no_marks(self) -> None:
        self.assertEqual(reasons({4: 0.3}, []), [])


class MarkListTests(unittest.TestCase):
    def test_marks_of_every_kind_are_sorted_by_time(self) -> None:
        parts = ((1.2, -30), (0.3, -10), (1.5, -30), (1, -math.inf), (0.1, 0.5), (1, -30))
        steps = tuple(level for length, level in parts for _ in range(round(length * 100)))
        marks = find_marks(Levels(steps, steps), find_hits(steps), [1, 4], 30)
        self.assertEqual(
            list(map(str, marks)),
            [
                "0:01.000 to 0:01.200: hit 0.20 s (6 frames) after the scene change",
                "0:03.000 to 0:04.000: silence for 1.00 s",
                "0:04.000 to 0:04.100: peak +0.5 dBTP, above the limit of -1.5 dBTP",
            ],
        )
        self.assertEqual(marks[0].label, "hit 0.20 s after the change")


if __name__ == "__main__":
    unittest.main()
