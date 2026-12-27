from __future__ import annotations

import importlib.util
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from reelskit import ci
from reelskit.film.hyperframes import INSTALL, PROGRAM
from reelskit.film.stabilize import FILTERS as STABILIZE_FILTERS
from reelskit.motion.camera import CHROMIUM_FIX, NOT_INSTALLED
from reelskit.motion.render import PACKAGES, packages_fix
from reelskit.project import workspace
from reelskit.sound import speech_filter, speech_model

PYTHON_FIX = {
    "win32": "winget install Python.Python.3.14",
    "darwin": "brew install python@3.14",
    "linux": "sudo apt install python3.14-venv",
}
FFMPEG_FIX = {
    "win32": "winget install Gyan.FFmpeg",
    "darwin": "brew install ffmpeg-full && brew link --overwrite --force ffmpeg-full",
    "linux": "sudo apt install ffmpeg",
}

FILTERS = ("drawtext", "loudnorm", "tmix")
ENCODERS = ("libx264", "aac")
SHARED = ("python", "ffmpeg", "work folder")
ENGINES = {
    "ffmpeg": SHARED,
    "motion": (*SHARED, "packages", "chromium"),
    "hyperframes": (*SHARED, "hyperframes"),
}


@dataclass(frozen=True, slots=True)
class Finding:
    """One checked part. ``fix`` is a command or a piece of advice for a part that does not work.

    An ``optional`` part is only for people who already use that engine.
    """

    name: str
    ok: bool
    message: str
    fix: str = ""
    optional: bool = False


def check_python(system: str) -> Finding:
    result = ci.check_python()
    return Finding("python", result.ok, result.message, PYTHON_FIX[system])


def _listed(kind: str) -> set[str]:
    """Names of the filters or encoders built into ffmpeg."""
    command = ["ffmpeg", "-hide_banner", f"-{kind}"]
    result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    return set(re.findall(r"^ \S+ +(\w+) ", result.stdout, re.MULTILINE))


def check_ffmpeg(system: str) -> Finding:
    if absent := [program for program in ("ffmpeg", "ffprobe") if shutil.which(program) is None]:
        return Finding("ffmpeg", False, f"{' and '.join(absent)} not found in PATH", FFMPEG_FIX[system])
    available = _listed("filters") | _listed("encoders")
    missing = [name for name in (*FILTERS, *ENCODERS) if name not in available]
    message = f"this build has no {', '.join(missing)}" if missing else "found, with every needed filter and encoder"
    return Finding("ffmpeg", not missing, message, FFMPEG_FIX[system])


def check_stabilizing(system: str) -> Finding:
    """Look for the filters that only a stabilized clip needs. Not every build of ffmpeg has them."""
    available = _listed("filters") if shutil.which("ffmpeg") else set()
    missing = [name for name in STABILIZE_FILTERS if name not in available]
    message = f"ffmpeg has no {' and '.join(missing)}" if missing else "ffmpeg can steady shaky clips"
    return Finding("stabilize", not missing, message, FFMPEG_FIX[system], optional=True)


def check_work_folder(root: Path) -> Finding:
    folder = root / workspace.WORK
    try:
        with tempfile.TemporaryFile(dir=folder if folder.is_dir() else root):
            return Finding("work folder", True, "can be written")
    except OSError as error:
        advice = "run reels in a folder where you can create files"
        return Finding("work folder", False, f"cannot write to {folder}: {error.strerror}", advice)


def check_packages() -> Finding:
    missing = [name for name in PACKAGES if importlib.util.find_spec(name) is None]
    message = f"missing {', '.join(missing)}" if missing else "numpy, scipy and playwright are installed"
    return Finding("packages", not missing, message, packages_fix())


def check_chromium(system: str) -> Finding:
    """Start the browser, because a missing system library shows up only then."""
    fix = CHROMIUM_FIX[system]
    if importlib.util.find_spec("playwright") is None:
        return Finding("chromium", False, "cannot be checked without the playwright package", fix)
    from playwright.sync_api import Error, sync_playwright

    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            version = browser.version
            browser.close()
    except Error as error:
        missing = NOT_INSTALLED in str(error)
        return Finding("chromium", False, "is not installed" if missing else "is installed but does not start", fix)
    return Finding("chromium", True, f"version {version} starts")


def check_hyperframes() -> Finding:
    program = shutil.which(PROGRAM)
    if program is None:
        return Finding(PROGRAM, False, "not installed", f"{INSTALL} (needs Node.js 22.19 or newer)", optional=True)
    result = subprocess.run([program, "--version"], capture_output=True, text=True, check=False)
    ok = result.returncode == 0
    message = f"version {result.stdout.strip()} starts" if ok else "is installed but does not start"
    return Finding(PROGRAM, ok, message, INSTALL, optional=True)


def check_speech() -> Finding:
    missing = ", ".join(speech_model.missing_packages())
    message = f"missing {missing} for captions from a recording" if missing else "faster-whisper is installed"
    return Finding("speech", not missing, message, packages_fix(speech_model.EXTRA), optional=True)


def check_whisper_filter() -> Finding:
    problem = speech_filter.shortcoming() if shutil.which("ffmpeg") else "cannot be checked without ffmpeg"
    fix = "a build of ffmpeg 9.0 or newer with whisper, only for captions from a recording without faster-whisper"
    return Finding("whisper filter", not problem, problem or "found, with word times", fix, optional=True)


def examine(root: Path) -> list[Finding]:
    system = sys.platform if sys.platform in FFMPEG_FIX else "linux"
    return [
        check_python(system),
        check_ffmpeg(system),
        check_stabilizing(system),
        check_work_folder(root),
        check_packages(),
        check_chromium(system),
        check_hyperframes(),
        check_speech(),
        check_whisper_filter(),
    ]


def ready_engines(findings: list[Finding]) -> list[str]:
    working = {finding.name for finding in findings if finding.ok}
    return [engine for engine, parts in ENGINES.items() if working.issuperset(parts)]
