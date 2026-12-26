from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from reelskit.motion import access
from reelskit.motion.network import address_problems
from reelskit.project import theme
from reelskit.schema import SpecError, build, read_object
from reelskit.standards import FRAME_RATES, LAYOUT_SIZE, MAX_DURATION_S, MAX_LUFS, MIN_DURATION_S, MIN_LUFS, TARGET_LUFS


@dataclass(frozen=True, slots=True)
class MotionSpec:
    """Settings of an HTML film.

    ``width`` and ``height`` are the layout of the page, not the output size. ``shutter`` is the exposed fraction of
    each frame. ``allow_network`` lists the addresses outside the film and ``allow_folders`` the folders outside the
    project that the page may use.
    """

    page: str
    duration: float
    score: str | None = None
    width: int = LAYOUT_SIZE[0]
    height: int = LAYOUT_SIZE[1]
    fps: int = 30
    samples: int = 16
    shutter: float = 0.5
    audio_lufs: float = TARGET_LUFS
    allow_network: tuple[str, ...] = ()
    allow_folders: tuple[str, ...] = ()

    @property
    def frames(self) -> int:
        return round(self.duration * self.fps)

    def sample_times(self, frame: int) -> list[float]:
        """Moments inside the open shutter that are averaged into one motion-blurred frame."""
        return [(frame + index / self.samples * self.shutter) / self.fps for index in range(self.samples)]


def load_spec(path: Path) -> MotionSpec:
    spec = build(MotionSpec, read_object(path), path.name)
    rules = {
        "duration must be greater than 0": spec.duration > 0,
        "fps must be greater than 0": spec.fps > 0,
        "samples must be 1 or more": spec.samples >= 1,
        "shutter must be from 0 to 1": 0 <= spec.shutter <= 1,
    }
    if broken := [f"{path.name}: {rule}" for rule, met in rules.items() if not met]:
        raise SpecError(broken)
    return spec


def problems(spec: MotionSpec, root: Path) -> list[str]:
    found = theme.problems(root)
    if (spec.width, spec.height) != LAYOUT_SIZE:
        found.append("motion.json: width and height must be 1080 x 1920, choose the output with --size")
    if spec.fps not in FRAME_RATES:
        found.append(f"motion.json: fps must be one of: {', '.join(map(str, FRAME_RATES))}")
    if not MIN_DURATION_S <= spec.duration <= MAX_DURATION_S:
        found.append(f"motion.json: duration must be from {MIN_DURATION_S} to {MAX_DURATION_S} seconds")
    if not MIN_LUFS <= spec.audio_lufs <= MAX_LUFS:
        found.append(f"motion.json: audio_lufs must be from {MIN_LUFS:g} to {MAX_LUFS:g}, not {spec.audio_lufs:g}")
    for source in (spec.page, spec.score):
        if source is not None and not (root / source).is_file():
            found.append(f"motion.json: missing file {source}")
    found += address_problems(spec.allow_network)
    if spec.score is not None and Path(spec.score).suffix.lower() != ".py":
        found.append(f"motion.json: score must be a Python file with a compose() function, not {spec.score}")
    return found + access.problems(root, spec.page, spec.allow_folders)
