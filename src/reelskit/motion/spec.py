from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path

from reelskit.delivery.profiles import VERTICAL, Ratio, ratio_of
from reelskit.delivery.settings import own_ratio, read_json
from reelskit.motion import access
from reelskit.motion.network import address_problems
from reelskit.project import params, theme
from reelskit.schema import SpecError, build, read_object
from reelskit.sound.target import TargetFields
from reelskit.standards import FRAME_RATES, LAYOUT_SIZE, MAX_DURATION_S, MIN_DURATION_S


@dataclass(frozen=True, slots=True)
class MotionSpec(TargetFields):
    """Settings of an HTML film.

    ``width`` and ``height`` are the layout of the page for the chosen ratio, not the output size, and a file can name
    only the vertical one. ``shutter`` is the exposed fraction of each frame. ``allow_network`` lists the addresses
    outside the film and ``allow_folders`` the folders outside the project that the page may use. ``params`` holds the
    finished values of the parameters.
    """

    page: str
    duration: float
    score: str | None = None
    width: int = LAYOUT_SIZE[0]
    height: int = LAYOUT_SIZE[1]
    fps: int = 30
    samples: int = 16
    shutter: float = 0.5
    target_lufs: float | None = None
    audio_lufs: float | None = None
    allow_network: tuple[str, ...] = ()
    allow_folders: tuple[str, ...] = ()
    params: Mapping[str, params.Value] = field(default_factory=dict)

    @property
    def ratio(self) -> Ratio:
        return ratio_of(self.width, self.height) or VERTICAL

    @property
    def frames(self) -> int:
        return round(self.duration * self.fps)

    def sample_times(self, frame: int) -> list[float]:
        """Moments inside the open shutter that are averaged into one motion-blurred frame."""
        return [(frame + index / self.samples * self.shutter) / self.fps for index in range(self.samples)]


def load_spec(path: Path, ratio: Ratio | None = None, given: params.Given = params.NOTHING) -> MotionSpec:
    """Read a film for one ratio, or for the ``format`` in ``reel.json``. ``given`` replaces defaults of parameters."""
    data = read_object(path)
    chosen = params.choose(data, path.name, given)
    spec = build(MotionSpec, params.without_rules(data), path.name)
    rules = {
        "width and height must be 1080 x 1920, choose the output with --size and the shape with --ratio": (
            (spec.width, spec.height) == LAYOUT_SIZE
        ),
        "duration must be greater than 0": spec.duration > 0,
        "fps must be greater than 0": spec.fps > 0,
        "samples must be 1 or more": spec.samples >= 1,
        "shutter must be from 0 to 1": 0 <= spec.shutter <= 1,
    }
    if broken := [f"{path.name}: {rule}" for rule, met in rules.items() if not met]:
        raise SpecError(broken)
    shape = ratio or own_ratio(read_json(path.with_name("reel.json")))
    return replace(spec, width=shape.width, height=shape.height, params=chosen.values)


def problems(spec: MotionSpec, root: Path) -> list[str]:
    found = theme.problems(root)
    if spec.fps not in FRAME_RATES:
        found.append(f"motion.json: fps must be one of: {', '.join(map(str, FRAME_RATES))}")
    if not MIN_DURATION_S <= spec.duration <= MAX_DURATION_S:
        found.append(f"motion.json: duration must be from {MIN_DURATION_S} to {MAX_DURATION_S} seconds")
    found += [f"motion.json: {problem}" for problem in spec.loudness_problems()]
    for source in (spec.page, spec.score):
        if source is not None and not (root / source).is_file():
            found.append(f"motion.json: missing file {source}")
    found += address_problems(spec.allow_network)
    if spec.score is not None and Path(spec.score).suffix.lower() != ".py":
        found.append(f"motion.json: score must be a Python file with a compose() function, not {spec.score}")
    return found + access.problems(root, spec.page, spec.allow_folders)
