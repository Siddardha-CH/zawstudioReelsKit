from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from reelskit.cli import console, json_data
from reelskit.project.loudness_target import measured_target, project_of
from reelskit.sound.loudness import TRUE_PEAK_DB, NoSoundTrackError
from reelskit.sound.meter import (
    NOTICEABLE_LU,
    RANGE_S,
    SHORT_TERM_S,
    Moment,
    NoLoudnessError,
    SoundLevels,
    loudest_and_quietest,
    measure,
)
from reelskit.sound.target import CHOICE, LoudnessTarget, target_problems

NEAR_PEAK_DB = 2.0


def target_of(file: Path, choice: float | None) -> LoudnessTarget:
    """Return the target given on the command line, or the one of the project that made the file."""
    if found := target_problems("--target", choice):
        raise ValueError(found[0])
    if choice is not None:
        return LoudnessTarget(choice, CHOICE)
    project = project_of(file)
    target, problems = measured_target(project) if project else (LoudnessTarget(), [])
    for problem in problems:
        console.warning(problem)
    return target


def measure_or_explain(file: Path, target: LoudnessTarget) -> SoundLevels | None:
    """Measure a finished file, or print why it has no loudness."""
    console.provide(loudness_lufs=None, **json_data.loudness_target(target))
    try:
        sound = measure(file)
    except (NoSoundTrackError, NoLoudnessError) as error:
        print(console.status(False, str(error)))
        return None
    console.provide(loudness_lufs=sound.integrated, true_peak_db=sound.peak)
    return sound


def print_loudness(lufs: float, target: LoudnessTarget, meaning: str = "") -> int:
    ok = target.met_by(lufs)
    print(console.status(ok, f"loudness {lufs:.1f} LUFS, {target}{meaning}"))
    return 0 if ok else 1


def warn_about_peak(sound: SoundLevels, target: LoudnessTarget) -> bool:
    """Warn about a peak above the limit of mastering, and say whether it was too high."""
    excess = sound.peak - TRUE_PEAK_DB
    if excess <= 0:
        return False
    quieter = sound.integrated - excess
    advice = (
        f", or make the whole sound at least {excess:.1f} dB quieter"
        if quieter > target.lufs or target.met_by(quieter)
        else f". A quieter whole sound would miss the target of {target.lufs:g} LUFS"
    )
    console.warning(
        f"true peak {sound.peak:.1f} dB is above the limit of {TRUE_PEAK_DB:g} dB, so the sound can distort when an "
        f"app compresses it again: lower its loudest moments{advice}"
    )
    return True


def explain_quiet(sound: SoundLevels, target: LoudnessTarget) -> None:
    """Say why a film stays below its target although nothing is wrong with the render."""
    if sound.integrated > target.lufs or target.met_by(sound.integrated) or sound.peak < TRUE_PEAK_DB - NEAR_PEAK_DB:
        return
    console.warning(
        f"the peaks are already at {sound.peak:.1f} dB, so the film cannot be louder: add music or a voice, or, when "
        "other sounds play too, lower the volume of the sharpest ones, such as clicks"
    )


def print_report(file: Path, target: LoudnessTarget) -> int:
    """Print every level of a finished file. Only the integrated loudness decides about the exit code."""
    console.provide(file=file)
    sound = measure_or_explain(file, target)
    if sound is None:
        return 1
    code = print_loudness(sound.integrated, target, ": the average of the whole file, also called integrated loudness")
    if not warn_about_peak(sound, target):
        meaning = "the highest point of the sound wave, also between two samples"
        console.success(f"true peak {sound.peak:.1f} dB (limit {TRUE_PEAK_DB:g}): {meaning}")
    explain_quiet(sound, target)
    values = {"loudness_range_lu": sound.spread, "moments": sound.moments}
    console.show("\n".join(describe_changes(sound)), **values)
    return code


def describe_changes(sound: SoundLevels) -> list[str]:
    """Explain how the loudness changes over time, or why a short sound cannot show it."""
    if not sound.moments:
        needs = f"need at least {SHORT_TERM_S:g} seconds of sound"
        return [f"Note: loudness range, short-term loudness and the loudest and quietest moments {needs}."]
    highest = max(moment.lufs for moment in sound.moments)
    return [
        _describe_range(sound.spread),
        f"Highest short-term loudness: {highest:.1f} LUFS in the loudest {SHORT_TERM_S:g} seconds",
        *_describe_moments(sound.moments),
    ]


def _describe_range(spread: float | None) -> str:
    if spread is None:
        return f"Loudness range: not measured, it needs at least {RANGE_S:.1f} seconds with sound"
    return (
        f"Loudness range: {spread:.1f} LU between the quiet and the loud parts, only a hint in a film under 2 minutes"
    )


def _describe_moments(moments: Sequence[Moment]) -> list[str]:
    if len(moments) == 1:
        return [f"Loudest and quietest moments: none, they need more than {SHORT_TERM_S:g} seconds of sound"]
    loudest, quietest = loudest_and_quietest(moments)
    if not loudest:
        return [f"Loudest and quietest moments: none, the loudness changes by less than {NOTICEABLE_LU:g} LU"]
    if quietest:
        return [_moment_line("Loudest", loudest), _moment_line("Quietest", quietest)]
    no_room = all(moment.overlaps(loudest[0]) for moment in moments)
    reason = (
        f"fewer than {SHORT_TERM_S:g} seconds are left before and after the loudest moment"
        if no_room
        else f"no other {SHORT_TERM_S:g} seconds are clearly quieter"
    )
    return [_moment_line("Loudest", loudest), f"Quietest moment: none, {reason}"]


def _moment_line(kind: str, moments: Sequence[Moment]) -> str:
    places = [
        f"{moment.start:.1f} to {moment.end:.1f} s ({'silence' if moment.silent else f'{moment.lufs:.1f} LUFS'})"
        for moment in moments
    ]
    return f"{kind} moment{'s' if len(places) > 1 else ''}: {', '.join(places)}"
