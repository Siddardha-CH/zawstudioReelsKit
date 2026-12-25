from __future__ import annotations

from contextlib import suppress
from pathlib import Path

from reelskit.film.ffmpeg import LINE_SPACING
from reelskit.film.font import FontError, describe, load_font
from reelskit.film.hyperframes import PROGRAM as HYPERFRAMES
from reelskit.film.spec import FilmSpec, Scene, is_hex_color
from reelskit.project.margins import Element, violations
from reelskit.standards import (
    DEFAULT_FADE_S,
    FRAME_RATES,
    LAYOUT_SIZE,
    MAX_DURATION_S,
    MAX_TEXT_SIZE,
    MIN_DURATION_S,
    MIN_TEXT_SIZE,
)


def _shared_problems(spec: FilmSpec) -> list[str]:
    problems: list[str] = []
    if spec.fps not in FRAME_RATES:
        problems.append(f"fps must be one of: {', '.join(map(str, FRAME_RATES))}")
    if spec.size != LAYOUT_SIZE:
        problems.append("size is the layout and must be 1080 x 1920, choose the output with --size")
    if not MIN_DURATION_S <= spec.duration_s <= MAX_DURATION_S:
        problems.append(f"film length must be from {MIN_DURATION_S} to {MAX_DURATION_S} seconds")
    return problems


def _composition_problems(spec: FilmSpec, page: Path) -> list[str]:
    problems: list[str] = []
    if spec.provider != HYPERFRAMES:
        problems.append(f"composition needs the provider '{HYPERFRAMES}', not '{spec.provider}'")
    if page.suffix.lower() != ".html" or not page.is_file():
        problems.append(f"missing composition: {spec.composition} (give the path to its HTML file)")
    if unused := [name for name in ("scenes", "logo", "audio") if getattr(spec, name)]:
        problems.append(f"{', '.join(unused)}: not used with a composition, put them in its HTML file")
    return problems


def _text_problems(spec: FilmSpec, root: Path) -> list[str]:
    problems: list[str] = []
    if spec.provider == HYPERFRAMES:
        problems.append(f"the provider '{HYPERFRAMES}' needs a composition, the path to its HTML file")
    elif not spec.scenes:
        problems.append("scenes is empty, add at least one scene")
    if not is_hex_color(spec.background):
        problems.append(f"invalid background color: {spec.background}")
    for font in spec.fonts:
        if not (root / font).is_file():
            problems.append(f"missing font file: {font} (put it in work/assets/fonts)")
    if spec.logo is not None and not (root / spec.logo).is_file():
        problems.append(f"missing logo file: {spec.logo} (put it in work/assets/brand)")
    if spec.audio is not None:
        if not (root / spec.audio.file).is_file():
            problems.append(f"missing audio file: {spec.audio.file} (put it in work/assets/music)")
        if spec.audio.fade_in_s + spec.audio.fade_out_s > spec.duration_s:
            problems.append("audio: the fades are longer than the film")
    return problems


def _scene_problems(index: int, scene: Scene, spec: FilmSpec) -> list[str]:
    width, height = LAYOUT_SIZE
    problems: list[str] = []
    if scene.end > spec.duration_s:
        problems.append(f"scene {index} ends after the film ({scene.end:g} s > {spec.duration_s:g} s)")
    problems += [f"scene {index}: {problem}" for problem in _range_problems(scene)]
    for box in scene.boxes:
        if box.x < 0 or box.y < 0 or box.x + box.w > width or box.y + box.h > height:
            problems.append(f"a box in scene {index} leaves the frame")
    if scene.logo is not None:
        if spec.logo is None:
            problems.append(f"scene {index} shows a logo, but the film has no logo file")
        if scene.logo.x < 0 or scene.logo.y < 0 or scene.logo.x + scene.logo.w > width:
            problems.append(f"the logo in scene {index} leaves the frame")
    return problems


def _character_problems(spec: FilmSpec, root: Path) -> list[str]:
    problems: list[str] = []
    for index, scene in enumerate(spec.scenes, start=1):
        font = scene.font or spec.font
        with suppress(FontError):
            if missing := load_font(root / font).missing(scene.text):
                problems.append(f"scene {index}: {describe(font, missing)}")
    return problems


def font_notes(spec: FilmSpec, root: Path) -> list[str]:
    """Return fonts that cannot be checked. It is no problem, because ffmpeg reads more kinds of font files."""
    notes: list[str] = []
    for font in spec.fonts:
        if (root / font).is_file():
            try:
                load_font(root / font)
            except FontError as error:
                notes.append(f"{font} {error}, so its characters were not checked")
    return notes


def _has_valid_size(scene: Scene) -> bool:
    return MIN_TEXT_SIZE <= scene.size <= MAX_TEXT_SIZE


def _range_problems(scene: Scene) -> list[str]:
    """Check the values that decide whether the text can be seen. A wrong size leaves only a rough range for ``y``."""
    problems: list[str] = []
    size = scene.size if _has_valid_size(scene) else MIN_TEXT_SIZE
    if size != scene.size:
        problems.append(f"size is {scene.size}, it must be from {MIN_TEXT_SIZE} to {MAX_TEXT_SIZE} px")
    height = round(len(scene.lines) * size * LINE_SPACING)
    lowest = LAYOUT_SIZE[1] - height
    if lowest < 0:
        problems.append(f"the text is {height} px high, more than the frame, use fewer lines or a smaller size")
    elif not 0 <= scene.y <= lowest:
        problems.append(f"y is {scene.y}, it must be from 0 to {lowest} px to keep the whole text in the frame")
    length = round(scene.end - scene.start, 6)
    if not 0 <= scene.fade_s <= length and scene.fade_s != DEFAULT_FADE_S:
        problems.append(f"fade_s is {scene.fade_s:g}, it must be from 0 to {length:g} s, the length of the scene")
    return problems


def validate_film(spec: FilmSpec, root: Path) -> list[str]:
    """Return every rule the spec breaks. An empty list means it can be rendered."""
    problems = _shared_problems(spec)
    if spec.composition is not None:
        return problems + _composition_problems(spec, root / spec.composition)
    problems += _text_problems(spec, root) + _character_problems(spec, root)
    elements: list[Element] = []
    for index, scene in enumerate(spec.scenes, start=1):
        problems += _scene_problems(index, scene, spec)
        width = scene.estimated_width()
        if _has_valid_size(scene):
            elements.append(Element(name=f"scene {index}", x=(LAYOUT_SIZE[0] - width) / 2, width=width))
    return problems + violations(elements)
