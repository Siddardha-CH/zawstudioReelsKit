from __future__ import annotations

from functools import partial
from pathlib import Path

from reelskit.cli import console
from reelskit.delivery.profiles import Platform
from reelskit.delivery.settings import engine_file, read_json, target_platform
from reelskit.motion.camera import Camera, MotionError
from reelskit.motion.render import survey
from reelskit.motion.safe_area import Edge, look, problems, texts_outside
from reelskit.motion.spec import MotionSpec, load_spec
from reelskit.standards import OUTSIDE_LIMIT_S


def _values(edge: Edge) -> dict[str, object]:
    return {"text": edge.text, "side": edge.side, "outside_px": edge.distance, "at_s": edge.time}


def film_problems(project: Path) -> list[str]:
    """Look at the page of an animated film in a browser and return the texts that stay outside the safe area."""
    path = engine_file(project)
    console.provide(texts_outside=None)
    if path is None or path.name != "motion.json":
        print("Note: --deep looks at the page of an animated film, and this project has no motion.json.")
        return []
    spec = load_spec(path)
    moments = survey(spec, Path.cwd(), partial(look, spec))
    frames = f"`reels frames {project.as_posix()} --zones`"
    if any(moment.unread for moment in moments):
        print(f"Note: text in the iframe or the shadow root of the film page is not checked, look at it with {frames}.")
    if not any(moment.boxes for moment in moments):
        advice = f"look at text in a canvas or a picture with {frames}"
        print(f"Note: the film page has no text that the browser can measure, {advice}.")
        return []
    platform = target_platform(read_json(project / "data" / "reel.json"))
    found = texts_outside(moments, platform.zones)
    console.provide(texts_outside=[_values(edge) for edge in found])
    if not found:
        console.success(f"no text stays outside the safe area for {OUTSIDE_LIMIT_S:g} s")
    return problems(found)


def warn(spec: MotionSpec, platform: Platform, camera: Camera) -> None:
    """Warn about text outside the safe area during a render. The film may be meant so, so it does not stop."""
    try:
        found = problems(texts_outside(look(spec, camera), platform.zones))
    except MotionError as error:
        found = [f"the safe area was not checked: {error}"]
    for problem in found:
        console.warning(problem)
