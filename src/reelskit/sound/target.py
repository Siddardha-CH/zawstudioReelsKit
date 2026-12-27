"""The loudness that a film should have, and the rules for the number in a project file."""

from __future__ import annotations

from dataclasses import dataclass

from reelskit.schema import NUMBER_LIMIT
from reelskit.sound.loudness import within_target
from reelskit.standards import LOUDNESS_TOLERANCE_LU, MAX_LUFS, MIN_LUFS, TARGET_LUFS

DEFAULT = "default"
CHOICE = "your choice"


@dataclass(frozen=True, slots=True)
class LoudnessTarget:
    """A target, where its number comes from, and how far a finished film may be from it."""

    lufs: float = TARGET_LUFS
    source: str = DEFAULT
    tolerance_lu: float = LOUDNESS_TOLERANCE_LU

    def __str__(self) -> str:
        return f"target {round(self.lufs, 1):g} LUFS ({self.source})"

    def met_by(self, lufs: float) -> bool:
        return within_target(lufs, self.lufs, self.tolerance_lu)


def target_problems(name: str, value: object) -> list[str]:
    """Check a target as it is written in a file or on the command line. ``None`` means that nobody wrote one."""
    if value is None:
        return []
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not abs(value) < NUMBER_LIMIT:
        return [f"{name} must be a number"]
    if MIN_LUFS <= value <= MAX_LUFS:
        return []
    return [f"{name} must be from {MIN_LUFS:g} to {MAX_LUFS:g}, not {value:g}"]


class TargetFields:
    """Reads the target of a film file, which has the older name ``audio_lufs`` in older projects."""

    __slots__ = ()

    target_lufs: float | None
    audio_lufs: float | None

    @property
    def chosen_lufs(self) -> float | None:
        return self.audio_lufs if self.target_lufs is None else self.target_lufs

    @property
    def lufs(self) -> float:
        return TARGET_LUFS if self.chosen_lufs is None else self.chosen_lufs

    def loudness_problems(self) -> list[str]:
        if self.target_lufs is not None and self.audio_lufs is not None:
            return ["target_lufs and audio_lufs are two names for the same loudness, keep only target_lufs"]
        return target_problems("target_lufs", self.target_lufs) + target_problems("audio_lufs", self.audio_lufs)
