import tempfile
import unittest
from fractions import Fraction
from pathlib import Path
from typing import Any
from unittest import mock

from reelskit.delivery.recording import Recording
from reelskit.delivery.scenes import Scene
from reelskit.film.clips import Source
from reelskit.project import scene_sheet
from reelskit.project.canvas import Canvas, text_width
from reelskit.project.scene_sheet import Layout, layout, save_sheets, shown_size
from support import touch

PICTURE = "#0A141E"


def recording(name: str, size: tuple[int, int] = (720, 1280)) -> Recording:
    return Recording(Source(Path(name), size, 60.0, has_sound=True), size, Fraction(30), 2)


def scenes(count: int, file: str = "video/talk.mp4") -> list[Scene]:
    return [Scene(number, file, (number - 1) * 2, number * 2) for number in range(1, count + 1)]


class LayoutTests(unittest.TestCase):
    def test_pictures_keep_their_shape(self) -> None:
        self.assertEqual([shown_size(size) for size in ((1080, 1920), (1920, 1080))], [(225, 400), (400, 225)])
        self.assertEqual(shown_size((2, 4000)), (1, 400))

    def test_cells_do_not_overlap_and_stay_on_the_sheet(self) -> None:
        for sizes in ([(1080, 1920)], [(1920, 1080)], [(1080, 1920), (1920, 1080)]):
            cells = layout([recording("a.mp4", size) for size in sizes], 500)
            last = cells.place(cells.columns * cells.rows - 1)
            self.assertLessEqual(last[0] + cells.width, scene_sheet.SHEET_WIDTH)
            self.assertLessEqual(last[1] + cells.height, scene_sheet.SHEET_HEIGHT)
            self.assertGreaterEqual(cells.place(1)[0], cells.place(0)[0] + cells.width)
            self.assertGreaterEqual(cells.width, max(shown_size(size)[0] for size in sizes))

    def test_few_scenes_give_a_narrow_sheet(self) -> None:
        self.assertEqual([layout([recording("a.mp4")], count).columns for count in (1, 5, 500)], [3, 5, 8])
        self.assertEqual(Layout(200, 300, 3, 2).place(4), (232, 348))


class SheetTests(unittest.TestCase):
    """The pictures of the recordings and the PNG files are replaced, so the tests need no ffmpeg."""

    def setUp(self) -> None:
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory())) / "out" / "footage"
        self.read: list[tuple[str, str]] = []
        self.missing: set[str] = set()
        self.enterContext(mock.patch.object(scene_sheet, "choose_font", return_value=Path("font.ttf")))
        self.enterContext(mock.patch.object(scene_sheet, "run_ffmpeg", self.run_ffmpeg))

    def run_ffmpeg(self, *command: str) -> bytes:
        name, second = Path(command[command.index("-i") + 1]).name, command[command.index("-ss") + 1]
        self.read.append((name, second))
        if second in self.missing:
            return b""
        if name == "broken.mp4":
            raise RuntimeError("ffmpeg failed")
        width, height = command[command.index("-vf") + 1].split("scale=")[1].split(",")[0].split(":")
        pixels = int(width) * int(height)
        return bytes([0x14]) * pixels + bytes([0x1E]) * pixels + bytes([0x0A]) * pixels

    def draw(self, *parts: Scene, sizes: Any = None) -> Canvas:
        recordings = {scene.file: recording(scene.file, (sizes or {}).get(scene.file, (720, 1280))) for scene in parts}
        drawn: list[Canvas] = []

        def save(canvas: Canvas, out: Path, _: Path) -> Path:
            drawn.append(canvas)
            return touch(out, b"png")

        with mock.patch.object(Canvas, "save", save):
            save_sheets(parts, recordings, self.folder, "Scenes of film")
        return drawn[0]

    def texts(self, canvas: Canvas) -> list[str]:
        return [label.text for label in canvas.labels]

    def test_every_picture_has_its_time_below_it(self) -> None:
        canvas = self.draw(*scenes(5))
        cells = layout([recording("video/talk.mp4")], 5)
        times = [label for label in canvas.labels if " to " in label.text]
        self.assertEqual([label.text for label in times][:2], ["0:00.000 to 0:02.000", "0:02.000 to 0:04.000"])
        self.assertEqual(len(times), 5)
        for index, label in enumerate(times):
            x, y = cells.place(index)
            self.assertEqual(canvas.color_at(x + 100, y + 399), PICTURE)
            self.assertEqual(canvas.color_at(x + 100, y + 400), "#FFFFFF")
            self.assertEqual(label.x, x)
            self.assertTrue(400 < label.baseline - y < cells.height)
        self.assertEqual([second for _, second in sorted(self.read)], [f"{second}.000" for second in (1, 3, 5, 7, 9)])

    def test_number_of_a_very_flat_picture_does_not_cover_its_time(self) -> None:
        canvas = self.draw(*scenes(1), sizes={"video/talk.mp4": (2000, 40)})
        time = next(label for label in canvas.labels if " to " in label.text)
        letters = range(time.baseline - scene_sheet.TEXT_SIZE, time.baseline)
        self.assertEqual({canvas.color_at(time.x, y) for y in letters}, {"#FFFFFF"})

    def test_file_name_is_shown_only_when_there_are_several_files(self) -> None:
        self.assertNotIn("video/talk.mp4", self.texts(self.draw(*scenes(2))))
        other = Scene(3, "video/dzień 1/pokój.mov", 0, 2)
        texts = self.texts(self.draw(*scenes(2), other, sizes={other.file: (1920, 1080)}))
        self.assertEqual((texts.count("video/talk.mp4"), texts.count(other.file)), (2, 1))

    def test_long_path_keeps_its_end_and_fits(self) -> None:
        long = Scene(1, f"video/{'very long folder/' * 9}take 12.mp4", 0, 2)
        name = next(text for text in self.texts(self.draw(long, *scenes(1))) if text.startswith("…"))
        self.assertTrue(name.endswith("take 12.mp4"))
        self.assertLessEqual(text_width(name, scene_sheet.TEXT_SIZE), 225)

    def test_start_of_a_scene_is_shown_when_its_middle_has_no_picture(self) -> None:
        self.missing = {"3.000"}
        self.assertNotIn("no picture", self.texts(self.draw(*scenes(2))))
        self.assertIn(("talk.mp4", "1.999"), self.read)

    def test_unreadable_picture_is_marked_and_the_others_are_kept(self) -> None:
        texts = self.texts(self.draw(Scene(1, "video/broken.mp4", 0, 2), Scene(2, "video/talk.mp4", 0, 2)))
        self.assertEqual(texts.count("no picture"), 1)
        self.assertEqual(texts.count("0:00.000 to 0:02.000"), 2)

    def test_many_scenes_need_more_sheets_and_old_ones_go(self) -> None:
        own = [touch(self.folder / name) for name in ("sheet-02-notes.png", "sheet-ab.png", "scenes.json")]
        recordings = {"video/talk.mp4": recording("video/talk.mp4")}
        cells = layout(recordings.values(), 100)
        with mock.patch.object(Canvas, "save", lambda _, out, __: touch(out)):
            many = save_sheets(scenes(cells.columns * cells.rows + 1), recordings, self.folder, "Scenes")
            self.assertEqual([file.name for file in many], ["sheet-01.png", "sheet-02.png"])
            self.assertEqual([len(page) for page in many.values()], [cells.columns * cells.rows, 1])
            self.assertTrue(all(file.is_file() for file in many))
            save_sheets(scenes(2), recordings, self.folder, "Scenes")
        self.assertEqual({file.name for file in self.folder.iterdir()}, {"sheet-01.png", *(file.name for file in own)})


if __name__ == "__main__":
    unittest.main()
