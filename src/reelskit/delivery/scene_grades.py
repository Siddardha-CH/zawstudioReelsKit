"""Grades the scenes of recordings by their light, sharpness, shake and sound, and sorts them from best to worst."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from reelskit import progress
from reelskit.delivery.recording import Recording
from reelskit.delivery.scene_measures import Measures, measure_scene
from reelskit.delivery.scenes import Scene
from reelskit.sound.bands import Bands
from reelskit.standards import (
    BLURRED_EDGE,
    DARK_SCENE_LIGHT,
    MIN_SPEECH_OVER_LOW_TONES_DB,
    MIN_SPEECH_OVER_NOISE_DB,
    QUIET_LOW_TONES_DB,
    QUIET_SCENE_DB,
    SHAKY_CAMERA,
    SOFT_EDGE,
    TOO_DARK_SCENE_LIGHT,
    UNSTEADY_CAMERA,
    VERY_BRIGHT_SCENE_LIGHT,
    WIND_DEEP_TONES_DB,
)

GOOD, FAIR, POOR, NOT_GRADED = GRADES = ("good", "fair", "poor", "not graded")
WORST = 3.0
WORKERS = 4


@dataclass(frozen=True, slots=True)
class Flaw:
    """A problem of a scene with the numbers that show it. It is slight above 0 and serious from ``severity`` 1 on."""

    name: str
    fact: str
    severity: float

    def __str__(self) -> str:
        return f"{self.name} ({self.fact})"


@dataclass(frozen=True, slots=True)
class GradedScene:
    """A scene with its measured numbers, or without them when its pictures cannot be read."""

    scene: Scene
    measures: Measures | None
    picture: tuple[Flaw, ...] = ()
    sound: tuple[Flaw, ...] = ()

    @property
    def flaws(self) -> tuple[Flaw, ...]:
        return self.picture + self.sound

    @property
    def grade(self) -> str:
        """Sound alone never makes a scene poor, because other sound can replace it."""
        if self.measures is None:
            return NOT_GRADED
        if any(flaw.severity >= 1 for flaw in self.picture):
            return POOR
        return FAIR if self.flaws else GOOD

    @property
    def summary(self) -> str:
        names = ", ".join(flaw.name for flaw in self.flaws)
        return f"{self.grade}: {names}" if names else self.grade


def _flaw(slight: str, serious: str, fact: str, severity: float) -> list[Flaw]:
    return [Flaw(serious if severity >= 1 else slight, fact, min(severity, WORST))] if severity > 0 else []


def _light(measures: Measures) -> list[Flaw]:
    """A white page in a screen recording looks like too much light, so a very bright picture is never poor."""
    severity = (DARK_SCENE_LIGHT - measures.bright) / (DARK_SCENE_LIGHT - TOO_DARK_SCENE_LIGHT)
    if severity > 0:
        return _flaw("dark", "too dark", f"bright parts at {measures.bright:.0f} %", severity)
    if measures.dark < VERY_BRIGHT_SCENE_LIGHT:
        return []
    return [Flaw("very bright", f"dark parts at {measures.dark:.0f} %", 0.5)]


def _sharpness(measures: Measures) -> list[Flaw]:
    if measures.edge is None:
        return [Flaw("no clear edges", f"light from {measures.dark:.0f} to {measures.bright:.0f} %", WORST)]
    severity = (measures.edge - SOFT_EDGE) / (BLURRED_EDGE - SOFT_EDGE)
    return _flaw("soft", "out of focus", f"edges {measures.edge:.1f} pixels wide", severity)


def _steadiness(measures: Measures) -> list[Flaw]:
    if measures.shake is None:
        return []
    severity = (measures.shake - UNSTEADY_CAMERA) / (SHAKY_CAMERA - UNSTEADY_CAMERA)
    return _flaw("unsteady", "shaky", f"moves by {measures.shake:.1f} % of the picture", severity)


def _background(sound: Bands) -> list[Flaw]:
    severity = 1 - (sound.speech - sound.noise) / MIN_SPEECH_OVER_NOISE_DB
    if sound.speech < QUIET_SCENE_DB:
        return []
    name = "loud background"
    return _flaw(name, name, f"quiet moments {sound.noise:.0f} dB, loud ones {sound.speech:.0f} dB", severity)


def _wind(sound: Bands) -> list[Flaw]:
    """Music has low tones too, but almost none below 20 Hz."""
    if sound.low < QUIET_LOW_TONES_DB or sound.deep < sound.low - WIND_DEEP_TONES_DB:
        return []
    severity = 1 - (sound.speech - sound.low) / MIN_SPEECH_OVER_LOW_TONES_DB
    name = "loud wind or rumble"
    return _flaw(name, name, f"low tones {sound.low:.0f} dB, speech range {sound.speech:.0f} dB", severity)


def grade(scene: Scene, measures: Measures | None) -> GradedScene:
    if measures is None:
        return GradedScene(scene, None)
    checks: Sequence[Callable[[Measures], list[Flaw]]] = (_light, _sharpness, _steadiness)
    picture = tuple(flaw for check in checks for flaw in check(measures))
    sound = (*_wind(measures.sound), *_background(measures.sound)) if measures.sound else ()
    return GradedScene(scene, measures, picture, sound)


def _order(graded: GradedScene) -> tuple[int, float, float, int]:
    """Put the grade first, then the picture, then the sound. Similar scenes keep the order of the recordings."""
    picture, sound = (round(sum(flaw.severity for flaw in flaws), 1) for flaws in (graded.picture, graded.sound))
    return GRADES.index(graded.grade), picture, sound, graded.scene.number


def grade_scenes(scenes: Sequence[Scene], recordings: Mapping[str, Recording]) -> list[GradedScene]:
    """Measure every scene and return them from the best to the worst."""

    def graded(scene: Scene) -> GradedScene:
        result = grade(scene, measure_scene(recordings[scene.file], scene))
        progress.advance()
        return result

    progress.start("grades of the scenes", len(scenes))
    with ThreadPoolExecutor(WORKERS) as pool:
        return sorted(pool.map(graded, scenes), key=_order)
