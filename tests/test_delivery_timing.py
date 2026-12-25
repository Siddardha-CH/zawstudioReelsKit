import math
import unittest

from reelskit.delivery.timing import Span, choose_span, first_frame, frame_at


class SpanTests(unittest.TestCase):
    def test_range_is_counted_in_whole_frames(self) -> None:
        span = choose_span(4, 8, 20, 30)
        self.assertEqual((span.frames, span.start, span.duration), (range(120, 240), 4, 4))
        self.assertEqual(choose_span(1.01, 1.99, 20, 30), Span(30, 60, 30))

    def test_missing_moment_means_the_edge_of_the_film(self) -> None:
        self.assertEqual(choose_span(None, 2, 10, 24).frames, range(48))
        self.assertEqual(choose_span(8, None, 10, 24).frames, range(192, 240))

    def test_range_outside_the_film_is_refused(self) -> None:
        for start, end in ((-1, 2), (4, 4), (5, 3), (0, 10.1), (10, None), (math.nan, 2), (0, math.nan)):
            with (
                self.subTest(start=start, end=end),
                self.assertRaisesRegex(ValueError, "choose a range from 0 to 10 s"),
            ):
                choose_span(start, end, 10, 30)

    def test_range_shorter_than_a_frame_is_refused(self) -> None:
        with self.assertRaisesRegex(ValueError, "shorter than one frame"):
            choose_span(1, 1.001, 10, 30)


class FrameTests(unittest.TestCase):
    def test_frame_on_screen_is_chosen(self) -> None:
        for second, frame in ((0, 0), (2.5, 75), (2.51, 75), (2.3, 69), (9.999, 299)):
            with self.subTest(second=second):
                self.assertEqual(frame_at(second, 10, 30), Span(frame, frame + 1, 30))
        self.assertEqual(frame_at(10.01, 10.012, 30).first, 299)

    def test_first_frame_is_never_before_the_moment(self) -> None:
        for second, frame in ((0, 0), (2.5, 75), (2.51, 76), (2.3, 69), (0.1 + 0.2, 9)):
            with self.subTest(second=second):
                self.assertEqual(first_frame(second, 30), frame)

    def test_moment_outside_the_film_is_refused(self) -> None:
        for second in (-0.1, 10, math.nan):
            with self.subTest(second=second), self.assertRaisesRegex(ValueError, "from 0 to less than 10 s"):
                frame_at(second, 10, 30)


if __name__ == "__main__":
    unittest.main()
