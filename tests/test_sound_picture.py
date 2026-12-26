import unittest
from collections import defaultdict
from dataclasses import replace
from itertools import pairwise

from reelskit.project.canvas import Canvas, text_width
from reelskit.project.captions import Caption
from reelskit.project.marks import Mark, find_marks
from reelskit.project.sound_picture import ALERT, AVERAGE, INK, LEFT, PEAK, RIGHT, WIDTH, Row, draw, split_rows, stack
from reelskit.project.timeline import Beats, Timeline
from reelskit.sound.levels import Hit, Levels


def timeline(duration: float, changes: tuple[float, ...] | None = (), level: float = -12) -> Timeline:
    steps = round(duration * 100)
    levels = Levels((level,) * steps, (level - 8,) * steps)
    return Timeline("reel", duration, levels, (), "read from a file", changes, "found in a file", {}, Beats())


def texts(canvas: Canvas) -> list[str]:
    return [label.text for label in canvas.labels]


def busy_minute() -> tuple[Timeline, list[Mark]]:
    """Build 60 seconds with 15 scenes, a caption every 1.5 s, two beats a second and hits moved by 0.2 s."""
    scenes = [
        Caption(start, start + 4, f"Scene {start // 4 + 1} has a headline that is long") for start in range(0, 60, 4)
    ]
    captions = [Caption(step * 1.5, step * 1.5 + 1.4, f"Caption {step + 1} says something") for step in range(40)]
    hits = tuple(Hit(moment + 0.2, 0.5) for moment in range(4, 60, 4))
    beats = Beats(tuple(step / 2 for step in range(120)), tuple(range(0, 60, 2)))
    film = replace(
        timeline(60, tuple(range(4, 60, 4))), hits=hits, texts={"scenes": scenes, "captions": captions}, beats=beats
    )
    return film, find_marks(film.levels, hits, film.changes or (), 30)


class RowTests(unittest.TestCase):
    def test_rows_have_the_same_whole_length(self) -> None:
        for duration, ends in ((60, [15, 30, 45, 60]), (3, [3]), (16, [8, 16]), (15.5, [8, 15.5]), (0.4, [0.4])):
            with self.subTest(duration):
                rows = split_rows(duration)
                self.assertEqual([row.end for row in rows], ends)
                self.assertEqual([row.start for row in rows], [0, *ends[:-1]])

    def test_time_becomes_a_place_inside_the_row(self) -> None:
        row = Row(15, 30, 90)
        self.assertEqual([row.x(second) for second in (10, 15, 16, 30, 99)], [92, 92, 182, 1442, 1442])

    def test_words_of_a_text_are_written_once_in_the_row_with_its_middle(self) -> None:
        rows = split_rows(45)
        for start, end, chosen in ((2, 4, [0]), (14, 17, [1]), (13, 16, [0]), (14, 31, [1]), (13, 17, [1])):
            with self.subTest(start=start, end=end):
                caption = Caption(start, end, "a")
                shown = [index for index, row in enumerate(rows) if row.shows(start, end) and row.has_words_of(caption)]
                self.assertEqual(shown, chosen)

    def test_spans_that_touch_go_to_different_levels(self) -> None:
        self.assertEqual(stack([(0, 100), (50, 80), (104, 120), (108, 200), (130, 140)]), [0, 1, 1, 0, 1])
        self.assertEqual(stack([]), [])


class PictureTests(unittest.TestCase):
    def test_busy_minute_fits_on_one_readable_picture(self) -> None:
        film, marks = busy_minute()
        canvas = draw(film, marks)
        self.assertEqual(canvas.width, 1480)
        self.assertLess(canvas.height, 1500)
        self.assertGreater(split_rows(60)[0].scale, 90)
        lines = defaultdict(list)
        for label in canvas.labels:
            left = label.x - round(text_width(label.text, label.size) * label.anchor)
            lines[label.baseline].append((left, left + text_width(label.text, label.size), label.text))
            self.assertGreaterEqual(label.size, 15)
        for line in map(sorted, lines.values()):
            self.assertGreaterEqual(line[0][0], 0, line)
            self.assertLessEqual(max(right for _, right, _ in line), WIDTH, line)
            for before, after in pairwise(line):
                self.assertLessEqual(before[1], after[0], (before, after))

    def test_every_moved_hit_is_marked_in_red_with_its_number(self) -> None:
        film, marks = busy_minute()
        self.assertEqual(len(marks), 14)
        canvas = draw(film, marks)
        self.assertIn("1 hit 0.20 s after the change", texts(canvas))
        self.assertIn("14 hit 0.20 s after the change", texts(canvas))
        line = LEFT + round(4.1 * (RIGHT - LEFT) / 15)
        self.assertIn(ALERT, {canvas.color_at(line, y) for y in range(92, 200)})

    def test_many_marks_in_one_row_show_only_their_numbers(self) -> None:
        marks = [Mark(1 + step / 10, 1 + step / 10 + 0.05, "hit 0.20 s after the change", "") for step in range(12)]
        shown = texts(draw(timeline(15), marks))
        self.assertIn("12", shown)
        self.assertNotIn("12 hit 0.20 s after the change", shown)

    def test_scene_change_is_a_line_through_the_wave(self) -> None:
        canvas = draw(timeline(10, (5,), level=-90), [])
        middle = (LEFT + RIGHT) // 2
        dark = [x for x in range(LEFT, RIGHT) if all(canvas.color_at(x, y) == INK for y in range(100, 190))]
        self.assertEqual(dark, [middle - 1, middle])

    def test_louder_sound_is_higher_and_peaks_above_the_limit_are_red(self) -> None:
        def column(level: float) -> list[str]:
            canvas = draw(timeline(5, level=level), [])
            return [canvas.color_at(LEFT + 300, y) for y in range(92, 210)]

        quiet, loud, clipped = column(-20), column(-6), column(3)
        self.assertLess(quiet.count(PEAK), loud.count(PEAK))
        self.assertLess(quiet.count(AVERAGE), loud.count(AVERAGE))
        self.assertNotIn(ALERT, loud)
        self.assertNotIn(PEAK, clipped)
        self.assertGreater(clipped.count(ALERT), 30)

    def test_legend_names_only_what_the_picture_shows(self) -> None:
        plain = texts(draw(timeline(5, None), []))
        self.assertIn("average level", plain)
        for text in ("scene change", "hit in the sound", "beat", "first beat of a bar", "place to check, see the list"):
            self.assertNotIn(text, plain)
        film, marks = busy_minute()
        self.assertLessEqual(
            {"scene change", "hit in the sound", "beat", "first beat of a bar"}, set(texts(draw(film, marks)))
        )

    def test_header_names_the_film_and_its_sources(self) -> None:
        self.assertIn("reel, 5 s", texts(draw(timeline(5), [])))
        self.assertIn(
            "Sound: read from a file.   Scene changes: 1, found in a file.", texts(draw(timeline(5, (2,)), []))
        )
        self.assertIn("Sound: read from a file.   Scene changes: found in a file.", texts(draw(timeline(5, None), [])))


if __name__ == "__main__":
    unittest.main()
