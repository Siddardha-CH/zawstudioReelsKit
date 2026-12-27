import re
import sys
import time
import unittest
from pathlib import Path

from live_support import LiveTestCase, raw_picture, run
from reelskit.integrations.events import EventLog
from reelskit.project import workspace

PAGE = '<!DOCTYPE html><html><body><script src="film.js"></script></body></html>'
FILM = "window.film = { ready: true, seek() { document.body.style.background = '%s'; } };"
WATCHED = """
import os, signal, sys, threading, time
from pathlib import Path

from reelskit.cli.app import main

project, film = Path(sys.argv[1]), sys.argv[2]
sheet = project / "out/frames.png"
LIMIT_S = 120


def new_sheet(old):
    content = sheet.read_bytes() if sheet.is_file() else b""
    return content if content != old and content.endswith(b"IEND\\xaeB`\\x82") else None


def next_sheet(old):
    while (content := new_sheet(old)) is None:
        time.sleep(0.05)
    return content


def save(text):
    (project / "film/film.js").write_text(text, encoding="utf-8")


def started_programs():
    # The browser and its helpers have the mark in their environment, which only Linux shows as files.
    mark = f"REELS_WATCH_TEST={os.getpid()}".encode()
    for folder in Path("/proc").glob("[0-9]*"):
        try:
            if int(folder.name) != os.getpid() and mark in (folder / "environ").read_bytes().split(b"\\0"):
                yield folder.name
        except OSError:
            pass


def work():
    first = next_sheet(b"")
    started = time.monotonic()
    save(film % "#0000FF")
    second = next_sheet(first)
    print(f"new sheet after {time.monotonic() - started:.1f} s", flush=True)
    save("window.film = {")
    time.sleep(3)
    save(film % "#00FF00")
    next_sheet(second)
    print("started programs:", *started_programs(), flush=True)
    if os.name == "nt":
        signal.raise_signal(signal.SIGINT)
    else:
        os.kill(os.getpid(), signal.SIGINT)


def give_up():
    time.sleep(LIMIT_S)
    os._exit(9)


os.environ["REELS_WATCH_TEST"] = str(os.getpid())
threading.Thread(target=give_up, daemon=True).start()
threading.Thread(target=work, daemon=True).start()
sys.exit(main(["watch", str(project)]))
"""


def is_running(process: str) -> bool:
    try:
        return "State:\tZ" not in Path("/proc", process, "status").read_text(encoding="utf-8")
    except OSError:
        return False


class WatchTests(LiveTestCase):
    def test_sheet_follows_the_film_through_a_mistake_until_ctrl_c(self) -> None:
        self.reels("init", "watched")
        project = self.root / "work/projects/watched"
        self.write("work/projects/watched/film/index.html", PAGE)
        self.write("work/projects/watched/film/film.js", FILM % "#FF0000")
        events = EventLog(self.root / workspace.EVENTS)
        before = len(events.read())

        result = run(sys.executable, "-c", WATCHED, project, FILM, cwd=self.root)

        self.assertEqual(result.returncode, 130, result.stdout + result.stderr)
        measured = re.search(r"new sheet after \d+\.\d s", result.stdout)
        assert measured, result.stdout
        print(measured[0])
        self.assertIn("[FAIL] the film page did not start", result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        if sys.platform == "linux":
            programs = re.search(r"started programs:(.*)", result.stdout)
            assert programs, result.stdout
            self.assertTrue(programs[1].split())
            deadline = time.monotonic() + 5
            while (left := list(filter(is_running, programs[1].split()))) and time.monotonic() < deadline:
                time.sleep(0.1)
            self.assertEqual(left, [])
        red, green, blue = raw_picture(project / "out/frames.png", 0, (1, 1), pixels="rgb24")
        self.assertGreater(green, 200)
        self.assertLess(max(red, blue), 60)
        self.assertEqual([record["event"] for record in events.read()[before:]], ["check_passed"])


if __name__ == "__main__":
    unittest.main()
