from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from itertools import combinations, product
from pathlib import Path

from reelskit.delivery.profiles import RATIOS, Platform, Ratio
from reelskit.film.captions import caption_blocks, caption_problems
from reelskit.film.clips import clip_problems
from reelskit.film.font import Font, FontError, describe, load_font, readable_font
from reelskit.film.hyperframes import PROGRAM as HYPERFRAMES
from reelskit.film.layout import Area, line_widths
from reelskit.film.picture import picture_size, scaled_height
from reelskit.film.spec import MUSIC, VOICE, FilmSpec, Logo, Scene, is_hex_color
from reelskit.film.track_checks import track_problems
from reelskit.film.tracks import all_tracks
from reelskit.project.margins import Element, violations
from reelskit.standards import (
    DEFAULT_FADE_S,
    FRAME_RATES,
    MAX_DUCK_DB,
    MAX_DURATION_S,
    MAX_TEXT_SIZE,
    MIN_DURATION_S,
    MIN_TEXT_SIZE,
)


def _shared_problems(spec: FilmSpec) -> list[str]:
    problems: list[str] = []
    if spec.fps not in FRAME_RATES:
        problems.append(f"fps must be one of: {', '.join(map(str, FRAME_RATES))}")
    if spec.size != spec.ratio.layout:
        *layouts, last = [f"{ratio.width} x {ratio.height}" for ratio in RATIOS.values()]
        sizes = f"{', '.join(layouts)} or {last}"
        problems.append(f"size is the layout and must be {sizes}, choose the output with --size")
    if not MIN_DURATION_S <= spec.duration_s <= MAX_DURATION_S:
        problems.append(f"film length must be from {MIN_DURATION_S} to {MAX_DURATION_S} seconds")
    return problems + spec.loudness_problems()


def _composition_problems(spec: FilmSpec, page: Path) -> list[str]:
    problems: list[str] = []
    if spec.provider != HYPERFRAMES:
        problems.append(f"composition needs the provider '{HYPERFRAMES}', not '{spec.provider}'")
    if page.suffix.lower() != ".html" or not page.is_file():
        problems.append(f"missing composition: {spec.composition} (give the path to its HTML file)")
    media = ("scenes", "logo", "audio", "voice", "music", "tracks", "captions", "params")
    if unused := [name for name in media if getattr(spec, name)]:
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
    return problems + _sound_problems(spec, root)


def _sound_problems(spec: FilmSpec, root: Path) -> list[str]:
    problems: list[str] = []
    for name, sound in spec.sounds.items():
        if not (root / sound.file).is_file():
            problems.append(f"missing {name} file: {sound.file} (put it in work/assets/music)")
        if sound.fade_in_s + sound.fade_out_s > spec.duration_s:
            problems.append(f"{name}: the fades are longer than the film")
    roles = {track.role for track in all_tracks(replace(spec, audio=None))}
    if spec.audio is not None and not roles.isdisjoint({VOICE, MUSIC}):
        advice = "use voice and music for a voice with music, or only audio for one sound file"
        problems.append(f"audio cannot be used together with voice or music: {advice}")
    if spec.duck_db is not None:
        if not 0 <= spec.duck_db <= MAX_DUCK_DB:
            problems.append(f"duck_db must be from 0 to {MAX_DUCK_DB:g}, not {spec.duck_db:g}")
        if not {VOICE, MUSIC} <= roles:
            problems.append("duck_db lowers the music under a voice, so it needs both voice and music")
    return problems + track_problems(spec, root)


def _logo_problems(index: int, logo: Logo, picture: tuple[int, int] | None, ratio: Ratio) -> list[str]:
    """Check the whole box of a logo. The height counts only when the size of the picture is known."""
    width, height = ratio.layout
    problems: list[str] = []
    if logo.w <= 0:
        problems.append(f"scene {index}: logo w is {logo.w}, it must be at least 1 px")
    logo_height = scaled_height(picture, logo.w) if picture is not None and logo.w > 0 else None
    if min(logo.x, logo.y) < 0 or logo.x + max(logo.w, 1) > width or logo.y + (logo_height or 1) > height:
        size = f"{logo.w} px wide" if logo_height is None else f"{logo.w} x {logo_height} px"
        place = f"{size} at x {logo.x} and y {logo.y}, the frame is {width} x {height} px"
        problems.append(f"the logo in scene {index} leaves the frame: {place}")
    return problems


def _scene_problems(index: int, scene: Scene, spec: FilmSpec, picture: tuple[int, int] | None) -> list[str]:
    width, height = spec.ratio.layout
    problems: list[str] = []
    if scene.end > spec.duration_s:
        problems.append(f"scene {index} ends after the film ({scene.end:g} s > {spec.duration_s:g} s)")
    for box in scene.boxes:
        if box.x < 0 or box.y < 0 or box.x + box.w > width or box.y + box.h > height:
            problems.append(f"a box in scene {index} leaves the frame")
    if scene.logo is not None:
        if spec.logo is None:
            problems.append(f"scene {index} shows a logo, but the film has no logo file")
        problems += _logo_problems(index, scene.logo, picture, spec.ratio)
    return problems


def _load_fonts(spec: FilmSpec, root: Path) -> dict[str, Font | None]:
    """Read each font of the film once. A font that cannot be read is None, and ``font_notes`` names it."""
    return {name: readable_font(root / name) for name in spec.fonts}


def _character_problems(spec: FilmSpec, fonts: dict[str, Font | None]) -> list[str]:
    problems: list[str] = []
    for name, block in spec.blocks.items():
        file = block.font or spec.font
        font = fonts[file]
        if font is not None and (missing := font.missing(block.text)):
            problems.append(f"{name}: {describe(file, missing)}")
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


def _range_problems(block: Scene, ratio: Ratio) -> list[str]:
    """Check the values that decide whether the text can be seen. A wrong size leaves only a rough range for ``y``."""
    problems: list[str] = []
    size = block.size if _has_valid_size(block) else MIN_TEXT_SIZE
    if size != block.size:
        problems.append(f"size is {block.size}, it must be from {MIN_TEXT_SIZE} to {MAX_TEXT_SIZE} px")
    height = replace(block, size=size).height
    lowest = ratio.height - height
    if lowest < 0:
        problems.append(f"the text is {height} px high, more than the frame, use fewer lines or a smaller size")
    elif not 0 <= block.top <= lowest:
        problems.append(f"y is {block.top}, it must be from 0 to {lowest} px to keep the whole text in the frame")
    length = round(block.end - block.start, 6)
    if not 0 <= block.fade_s <= length and block.fade_s != DEFAULT_FADE_S:
        problems.append(f"fade_s is {block.fade_s:g}, it must be from 0 to {length:g} s, the time of the text")
    return problems


def validate_film(spec: FilmSpec, root: Path, platform: Platform | None = None) -> list[str]:
    """Return every rule the spec breaks. An empty list means it can be rendered.

    With a ``platform`` the buttons that it draws at a side of the frame count too.
    """
    problems = _shared_problems(spec)
    if spec.composition is not None:
        return problems + _composition_problems(spec, root / spec.composition)
    fonts = _load_fonts(spec, root)
    problems += _text_problems(spec, root) + clip_problems(spec, root) + _character_problems(spec, fonts)
    picture = picture_size(root / spec.logo) if spec.logo is not None else None
    elements: list[Element] = []
    for index, scene in enumerate(spec.scenes, start=1):
        problems += _scene_problems(index, scene, spec, picture)
    for name, block in spec.blocks.items():
        problems += [f"{name}: {problem}" for problem in _range_problems(block, spec.ratio)]
        if _has_valid_size(block):
            width = max(line_widths(block, fonts[block.font or spec.font]))
            elements.append(Element(name=name, x=block.left(width, spec.ratio.width), width=width))
    problems += violations(elements, ratio=spec.ratio, platform=platform)
    return problems + caption_problems(spec, root, platform)


@dataclass(frozen=True, slots=True)
class _Shown:
    """Text with its name and the areas of its lines."""

    name: str
    block: Scene
    areas: list[Area]

    def crosses(self, other: _Shown) -> bool:
        """Say whether both texts are on screen together and have lines that cross."""
        together = max(self.block.start, other.block.start) < min(self.block.end, other.block.end)
        return together and any(area.meets(other_area) for area, other_area in product(self.areas, other.areas))


def _overlap_note(text: _Shown, others: Sequence[_Shown], advice: str) -> str:
    first, last, more = others[0], others[-1], len(others) - 1
    start, end = max(text.block.start, first.block.start), min(text.block.end, last.block.end)
    names = f"{text.name} and {first.name}" + (f" and {more} more" if more else "")
    return f"{names}: the texts overlap from {start:g} to {end:g} s, {advice}"


def overlapping_texts(spec: FilmSpec, root: Path) -> list[str]:
    """Name each pair of texts that are on screen together and have lines that cross.

    One message for each text covers all captions, because they stand in the same place.
    """
    fonts = _load_fonts(spec, root)

    def shown(blocks: Mapping[str, Scene]) -> list[_Shown]:
        return [
            _Shown(name, block, block.areas(line_widths(block, fonts[block.font or spec.font]), spec.ratio.width))
            for name, block in blocks.items()
        ]

    texts, captions = shown(spec.blocks), shown(caption_blocks(spec, root))
    advice = "change y, place or align of one of them, or its time"
    notes = [_overlap_note(text, [other], advice) for text, other in combinations(texts, 2) if text.crosses(other)]
    for text in texts:
        if found := [caption for caption in captions if text.crosses(caption)]:
            notes.append(_overlap_note(text, found, "change y of the text or of the captions"))
    return notes
