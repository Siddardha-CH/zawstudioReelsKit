from __future__ import annotations

import json
import math
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import unittest
from array import array
from collections.abc import Iterable
from itertools import pairwise
from pathlib import Path
from typing import Any

from reelskit.standards import LAYOUT_SIZE
from support import ROOT, touch

SYSTEM_FONTS = (
    "C:/Windows/Fonts/arial.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
)
DASH_LIST = """<MPD profiles="urn:mpeg:dash:profile:isoff-on-demand:2011" type="static"
mediaPresentationDuration="PT2S"><Period><AdaptationSet mimeType="video/mp4">
<Representation id="1" bandwidth="1"><BaseURL>{}</BaseURL></Representation>
</AdaptationSet></Period></MPD>"""
STOPPED_COMMAND = """
import os, signal, sys, threading, time
from pathlib import Path

from reelskit.cli.app import main


def files():
    return {file.name: file.stat().st_size for file in Path(sys.argv[1]).iterdir()}


def stop(before):
    while files() == before:
        time.sleep(0.002)
    if os.name == "nt":
        signal.raise_signal(signal.SIGINT)
    else:
        os.kill(os.getpid(), signal.SIGINT)


threading.Thread(target=stop, args=(files(),), daemon=True).start()
sys.exit(main(sys.argv[2:]))
"""


STRIPES = 8
NUMBERED = f"geq=lum='if(mod(floor(N/pow(2,floor(X*{STRIPES}/W))),2),235,16)':cb=128:cr=128"


def run(*command: str | Path, cwd: Path = ROOT) -> subprocess.CompletedProcess[str]:
    environment = os.environ | {"PYTHONUTF8": "1"}
    return subprocess.run(
        list(map(str, command)), cwd=cwd, env=environment, capture_output=True, encoding="utf-8", check=False
    )


def raw_picture(file: Path, moment: float, size: tuple[int, int], crop: str = "", pixels: str = "gray") -> bytes:
    """Return the pixels of one frame, optionally cropped with an ffmpeg expression such as ``iw:200:0:800``."""
    filters = f"{f'crop={crop},' if crop else ''}scale={size[0]}:{size[1]}:flags=area,format={pixels}"
    command = ["ffmpeg", "-v", "error", *(("-ss", str(moment)) if moment else ()), "-i", str(file)]
    command += ["-frames:v", "1", "-vf", filters, "-f", "rawvideo", "-"]
    return subprocess.run(command, capture_output=True, check=True).stdout


def raw_pictures(file: Path, size: tuple[int, int], pixels: str = "gray") -> list[bytes]:
    """Return the pixels of every frame of a film."""
    filters = f"scale={size[0]}:{size[1]}:flags=area,format={pixels}"
    command = ["ffmpeg", "-v", "error", "-i", str(file), "-vf", filters, "-fps_mode", "passthrough"]
    data = subprocess.run([*command, "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
    length = size[0] * size[1] * (3 if pixels == "rgb24" else 1)
    return [data[start : start + length] for start in range(0, len(data), length)]


def numbered_clip(file: Path, seconds: float) -> Path:
    """Make a clip with 30 fps. Its frames show their number as stripes: white is 1 and the lowest bit is first."""
    file.parent.mkdir(parents=True, exist_ok=True)
    source = f"color=gray:s=180x320:r=30:d={seconds},{NUMBERED}"
    run("ffmpeg", "-v", "error", "-f", "lavfi", "-i", source, "-c:v", "libx264", "-pix_fmt", "yuv420p", file)
    return file


def shaky_clip(file: Path) -> Path:
    """Film a cloudy still picture for three seconds with a hand that shakes up to 14 px in every direction."""
    file.parent.mkdir(parents=True, exist_ok=True)
    clouds = "color=gray:s=36x64:r=30:d=3,noise=alls=100:all_seed=3,scale=576:1024:flags=bicubic"
    hand = "crop=540:960:x='18+14*sin(n*1.9)':y='32+14*sin(n*2.3+1)'"
    made = run("ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", clouds, "-vf", hand, "-c:v", "libx264", file)
    assert made.returncode == 0, made.stderr
    return file


def restlessness(film: Path) -> float:
    """Return how much a pixel changes from picture to picture, on average."""
    pictures = raw_pictures(film, (108, 192))
    return statistics.fmean(abs(a - b) for old, new in pairwise(pictures) for a, b in zip(old, new, strict=True))


def stripe_number(stripes: bytes) -> int | None:
    """Read the number of a clip frame, or None when two frames are mixed."""
    if any(50 < value < 205 for value in stripes):
        return None
    return sum((value > 128) << bit for bit, value in enumerate(stripes))


def shown_colors(file: Path, moment: float, points: Iterable[tuple[int, int]]) -> list[tuple[int, ...]]:
    """Return the RGB values at points of the layout. A film is read as limited range BT.709, whatever its tags say."""
    video = file.suffix == ".mp4"
    width, height = LAYOUT_SIZE
    colors = "in_color_matrix=bt709:in_range=tv:" if video else ""
    filters = f"scale={width}:{height}:{colors}flags=accurate_rnd+full_chroma_int+full_chroma_inp,format=rgb24"
    command = ["ffmpeg", "-v", "error", *(("-ss", str(moment)) if video else ()), "-i", str(file)]
    command += ["-frames:v", "1", "-vf", filters, "-f", "rawvideo", "-"]
    pixels = subprocess.run(command, capture_output=True, check=True).stdout
    return [tuple(pixels[(y * width + x) * 3 :][:3]) for x, y in points]


def bright_rows(file: Path, moment: float) -> dict[int, tuple[int, int]]:
    """Return the first and the last bright column of every row of the layout that has one."""
    width, height = LAYOUT_SIZE
    bright = raw_picture(file, moment, LAYOUT_SIZE).translate(bytes(value > 128 for value in range(256)))
    rows = [bright[row * width : (row + 1) * width] for row in range(height)]
    return {number: (row.find(1), row.rfind(1)) for number, row in enumerate(rows) if 1 in row}


def picture_distance(first: tuple[Path, float], second: tuple[Path, float], pixels: str = "gray") -> float:
    """Return the mean difference between two moments of two films, from 0 to 255.

    Films with different color tags need ``rgb24``: for ``gray``, ffmpeg 6.1 copies the brightness and ignores the tags.
    """
    pictures = (raw_picture(file, moment, (90, 160), pixels=pixels) for file, moment in (first, second))
    return statistics.fmean(abs(a - b) for a, b in zip(*pictures, strict=True))


def picture_likeness(first: bytes, second: bytes) -> float:
    """Return the PSNR of two raw pictures in dB. Above 30 dB they are hard to tell apart."""
    noise = statistics.fmean((a - b) ** 2 for a, b in zip(first, second, strict=True))
    return 10 * math.log10(255**2 / noise) if noise else math.inf


def sound_start(file: Path) -> float:
    """Return the second at which the sound first reaches a tenth of its peak."""
    command = ["ffmpeg", "-v", "error", "-i", str(file), "-ac", "1", "-ar", "8000", "-f", "s16le", "-"]
    samples = array("h", subprocess.run(command, capture_output=True, check=True).stdout)
    limit = max(map(abs, samples)) / 10
    return next(index for index, value in enumerate(samples) if abs(value) >= limit) / 8000


def sound_levels(file: Path, filters: str) -> list[float]:
    """Return the level of the filtered sound in dB for every hundredth of a second."""
    command = ["ffmpeg", "-v", "error", "-i", str(file), "-af", filters, "-ac", "1", "-ar", "48000", "-f", "f32le", "-"]
    samples = array("f", subprocess.run(command, capture_output=True, check=True).stdout)
    parts = (samples[start : start + 480] for start in range(0, len(samples) - 479, 480))
    return [10 * math.log10(statistics.fmean(value * value for value in part) + 1e-12) for part in parts]


def film_loudness(file: Path) -> float:
    """Return the integrated loudness in LUFS as ffmpeg itself measures it."""
    report = run("ffmpeg", "-hide_banner", "-nostats", "-i", file, "-af", "ebur128", "-f", "null", "-").stderr
    return float(re.findall(r"^\s+I:\s+(\S+) LUFS", report, re.MULTILINE)[-1])


def sound_samples(file: Path) -> array[float]:
    """Return the sound of a file in one channel with 48 000 samples per second."""
    command = ["ffmpeg", "-v", "error", "-i", str(file), "-ac", "1", "-ar", "48000", "-f", "f32le", "-"]
    return array("f", subprocess.run(command, capture_output=True, check=True).stdout)


def difference_level(file: Path, parts: Iterable[Path]) -> float:
    """Return how loud the difference between a sound and the sum of its parts is, in dB below the sound."""
    whole, sounds = sound_samples(file), [sound_samples(part) for part in parts]
    pairs = [(value, sum(values)) for value, *values in zip(whole, *sounds, strict=False)]
    noise = statistics.fmean((value - total) ** 2 for value, total in pairs)
    return 10 * math.log10(noise / statistics.fmean(value * value for value, _ in pairs) + 1e-12)


def picture_stream(file: Path) -> str:
    """Return a hash of the encoded picture, which stays the same only when the picture is copied."""
    return run("ffmpeg", "-v", "error", "-i", file, "-map", "0:v", "-c", "copy", "-f", "md5", "-").stdout


def probe(file: Path) -> dict[str, dict[str, Any]]:
    """Return the streams of a media file by type."""
    result = run("ffprobe", "-v", "error", "-show_streams", "-of", "json", file)
    return {stream["codec_type"]: stream for stream in json.loads(result.stdout)["streams"]}


class LiveTestCase(unittest.TestCase):
    """Runs the real command line in an empty workspace. Films are kept when REELS_LIVE_OUTPUT is set."""

    def setUp(self) -> None:
        temporary = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="reels-live-")))
        kept = os.environ.get("REELS_LIVE_OUTPUT")
        self.root = Path(kept) / self.id().rsplit(".", 1)[-1] if kept else temporary
        self.root.mkdir(parents=True, exist_ok=True)

    def reels(self, *arguments: str | Path, code: int = 0) -> str:
        result = run(sys.executable, "-m", "reelskit", *arguments, cwd=self.root)
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, code, output)
        self.assertNotIn("Traceback", output)
        return output

    def old_film(self, project: Path) -> Path:
        return touch(project / "out" / f"{project.name}.mp4", b"old film")

    def assert_old_film(self, film: Path) -> None:
        self.assertEqual([(file.name, file.read_bytes()) for file in film.parent.iterdir()], [(film.name, b"old film")])

    def assert_survives_a_stop(self, film: Path, *options: str) -> None:
        """Render the project again and interrupt the command as soon as something changes next to the old film."""
        arguments: list[str | Path] = [film.parent, "render", film.parents[1], *options]
        result = run(sys.executable, "-c", STOPPED_COMMAND, *arguments, cwd=self.root)
        self.assertEqual(result.returncode, 130, result.stdout + result.stderr)
        self.assert_old_film(film)

    def assert_progress(self, output: str, *expected: str) -> None:
        """Compare the last line of every stage, and check that the log has only a few lines about each of them."""
        lines = [line.removeprefix("Render: ") for line in output.splitlines() if line.startswith("Render: ")]
        last = {line.split()[0]: ", ".join(line.split(", ")[:2]) for line in lines}
        self.assertEqual(list(last.values()), list(expected))
        self.assertLessEqual(len(lines), 11 * len(expected))

    def write(self, name: str, content: str | dict[str, Any]) -> Path:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content if isinstance(content, str) else json.dumps(content), encoding="utf-8")
        return path

    def set_reel(self, project: Path, **changes: Any) -> None:
        file = project / "data/reel.json"
        file.write_text(json.dumps(json.loads(file.read_text(encoding="utf-8")) | changes), encoding="utf-8")

    def assert_target_everywhere(self, project: Path, lufs: float, source: str) -> None:
        """Render the project and compare the measured film with the target that every command names."""
        target = f"target {lufs:g} LUFS ({source})"
        film = project / "out" / f"{project.name}.mp4"
        self.assertIn(f"[OK] loudness {target}", self.reels("check", project))
        self.assertIn(target, self.reels("render", project, "--quality", "draft", "--size", "720p"))
        self.assertIn(target, self.reels("loudness", film))
        self.assertAlmostEqual(film_loudness(film), lufs, delta=1)

    def font(self) -> str:
        source = next((Path(name) for name in SYSTEM_FONTS if Path(name).is_file()), None)
        if source is None:
            self.fail("no system font was found")
        target = self.root / "work/assets/fonts/Test.ttf"
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        return target.relative_to(self.root).as_posix()
