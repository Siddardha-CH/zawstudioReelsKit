from __future__ import annotations

import re
from dataclasses import asdict, dataclass, fields, replace
from math import log10
from pathlib import Path
from typing import Any

from reelskit.delivery.profiles import PLATFORMS, Platform
from reelskit.delivery.settings import read_json
from reelskit.delivery.timing import first_frame
from reelskit.film.clip_fill import Fill
from reelskit.film.layout import TextBlock, grown, place_problem, placed
from reelskit.film.stabilize import strength
from reelskit.project import theme
from reelskit.schema import SpecError, build, read_object
from reelskit.sound.target import TargetFields
from reelskit.standards import LAYOUT_SIZE

CLIP_FITS = ("cover", "contain")
VOICE, MUSIC, EFFECT = TRACK_ROLES = ("voice", "music", "effect")
COMPOSITION_DEFAULTS = {
    "provider": "hyperframes",
    "size": list(LAYOUT_SIZE),
    "background": "#000000",
    "font": "",
    "scenes": [],
}
_HEX_COLOR = re.compile(r"^#[0-9A-Fa-f]{6}$")


def is_hex_color(value: str) -> bool:
    return _HEX_COLOR.match(value) is not None


@dataclass(frozen=True, slots=True)
class Box:
    x: int
    y: int
    w: int
    h: int
    color: str

    def __post_init__(self) -> None:
        if not is_hex_color(self.color):
            raise ValueError(f"invalid box color: {self.color}")
        if self.w <= 0 or self.h <= 0:
            raise ValueError("a box needs a positive width and height")


@dataclass(frozen=True, slots=True)
class Logo:
    x: int
    y: int
    w: int


@dataclass(frozen=True, slots=True)
class Clip(Fill):
    """Own video behind the texts. ``volume`` is applied after the loudness target, and 0 leaves its sound out.

    ``stabilize`` is true, false or a strength.
    """

    file: str
    from_s: float = 0
    fit: str = "cover"
    volume: float = 0
    stabilize: object = False

    def __post_init__(self) -> None:
        if self.from_s < 0:
            raise ValueError("from_s cannot be negative")
        if self.fit not in CLIP_FITS:
            raise ValueError(f"fit must be {' or '.join(CLIP_FITS)}, not {self.fit!r}")
        if not 0 <= self.volume <= 1:
            raise ValueError("volume must be from 0 (no sound) to 1 (full)")
        for name, value in (("fill_color", self.fill_color), ("fill_end_color", self.fill_end_color)):
            if value is not None and not is_hex_color(value):
                raise ValueError(f"invalid {name}: {value}")
        self.check_fill(self.fit)
        strength(self.stabilize)


@dataclass(frozen=True, slots=True, kw_only=True)
class Scene(TextBlock):
    """Part of a film with one text of its own, or with several ``texts``. Only a scene with a clip needs no text.

    ``name`` is never shown. A sound uses it to follow the scene.
    """

    start: float
    end: float
    name: str = ""
    text: str = ""
    texts: tuple[TextBlock, ...] = ()
    boxes: tuple[Box, ...] = ()
    logo: Logo | None = None
    clip: Clip | None = None

    def __post_init__(self) -> None:
        if not self.text.strip() and not self.texts and self.clip is None:
            raise ValueError("text cannot be empty, only a scene with a clip can go without it")
        if not 0 <= self.start < self.end:
            name = self.text[:20] or (self.clip.file if self.clip else "")
            raise ValueError(f"scene '{name}': start must be lower than end")
        if self.texts:
            self._check_texts()
        else:
            self.check_layout()
        if not is_hex_color(self.color):
            raise ValueError(f"invalid color: {self.color}")

    def _check_texts(self) -> None:
        own = {field.name for field in fields(TextBlock)} - {"start"}
        if unused := [
            field.name for field in fields(self) if field.name in own and getattr(self, field.name) != field.default
        ]:
            raise ValueError(f"{', '.join(unused)}: not used with texts, each of the texts has its own")
        for number, block in enumerate(self.texts, start=1):
            if not is_hex_color(block.color):
                raise ValueError(f"text {number}: invalid color: {block.color}")
            if block.start is not None and not self.start <= block.start < self.end:
                limits = f"from {self.start:g} s and before {self.end:g} s, the time of the scene"
                raise ValueError(f"text {number}: start is {block.start:g}, it must be {limits}")

    @property
    def blocks(self) -> tuple[Scene, ...]:
        """Return each text as a scene of its own. A scene with one text is its only block, a clip alone has none."""
        times: dict[str, Any] = {"start": self.start, "end": self.end}
        own = ({name: value for name, value in asdict(block).items() if value is not None} for block in self.texts)
        return tuple(Scene(**times | values) for values in own) or ((self,) if self.text.strip() else ())

    def placed(self, platform: Platform) -> Scene:
        if self.texts:
            return replace(self, texts=tuple(placed(block, platform) for block in self.texts))
        return placed(self, platform)

    def grown(self, factor: float) -> Scene:
        if self.texts:
            return replace(self, texts=tuple(grown(block, factor) for block in self.texts))
        return grown(self, factor)

    def frames(self, fps: int) -> range:
        """Return the film frames from ``start`` up to, not including, ``end``, unmoved by rounded seconds."""
        return range(first_frame(self.start, fps), first_frame(self.end, fps))


@dataclass(frozen=True, slots=True)
class Audio:
    """Own music or voice. ``volume`` is applied after the loudness target, so 0.5 makes the film 6 dB quieter."""

    file: str
    start_s: float = 0
    volume: float = 1
    fade_in_s: float = 0
    fade_out_s: float = 0

    def __post_init__(self) -> None:
        if not 0 < self.volume <= 1:
            raise ValueError("volume must be above 0 and at most 1")
        if min(self.start_s, self.fade_in_s, self.fade_out_s) < 0:
            raise ValueError("start_s, fade_in_s and fade_out_s cannot be negative")


@dataclass(frozen=True, slots=True, kw_only=True)
class SoundTrack(Audio):
    """Sound that starts at its own time: ``at`` seconds after the start of the film, or of the scene with a name.

    The volumes of tracks only set the balance between them, because the finished mix is brought to the target.
    """

    role: str
    at: float = 0
    scene: str | None = None

    def __post_init__(self) -> None:
        Audio.__post_init__(self)
        if self.role not in TRACK_ROLES:
            raise ValueError(f"role must be {VOICE}, {MUSIC} or {EFFECT}, not '{self.role}'")
        if self.at < 0 and self.scene is None:
            raise ValueError(
                f"at is {self.at:g}, it must be 0 or more. Only a sound tied to a scene can start before it"
            )


@dataclass(frozen=True, slots=True)
class Captions:
    """Captions of a text film from a ``captions.json`` file. ``y`` is the top of the first line, as for a scene."""

    file: str
    size: int = 56
    color: str = "#FFFFFF"
    y: int = 1100
    font: str | None = None
    box_color: str | None = None

    def __post_init__(self) -> None:
        for name, value in (("color", self.color), ("box_color", self.box_color)):
            if value is not None and not is_hex_color(value):
                raise ValueError(f"invalid {name}: {value}")


@dataclass(frozen=True, slots=True)
class FilmSpec(TargetFields):
    """Text film made of scenes, or a HyperFrames film whose picture and sound come from its ``composition``."""

    duration_s: float
    size: tuple[int, int]
    background: str
    font: str
    scenes: tuple[Scene, ...]
    fps: int = 30
    provider: str = "ffmpeg"
    target_lufs: float | None = None
    audio_lufs: float | None = None
    logo: str | None = None
    audio: Audio | None = None
    captions: Captions | None = None
    voice: Audio | None = None
    music: Audio | None = None
    duck_db: float | None = None
    composition: str | None = None
    tracks: tuple[SoundTrack, ...] = ()

    @property
    def sounds(self) -> dict[str, Audio]:
        """Return the sound files of the film by the name of their field."""
        files = {"audio": self.audio, "voice": self.voice, "music": self.music}
        return {name: sound for name, sound in files.items() if sound is not None}

    @property
    def recordings(self) -> list[str]:
        """Own video, picture and sound files that the film shows or plays."""
        clips = [scene.clip for scene in self.scenes if scene.clip]
        shown = [file for clip in clips for file in (clip.file, clip.fill_image) if file]
        return [*shown, *(sound.file for sound in (*self.sounds.values(), *self.tracks))]

    @property
    def volume_db(self) -> float:
        """Difference between the finished film and its target, which is the volume of the loudest of its sounds.

        The volumes of ``tracks``, or of a voice and music, only set the balance, so their mix counts as one full sound.
        """
        volumes = [scene.clip.volume for scene in self.scenes if scene.clip and scene.clip.volume]
        is_mix = self.tracks or (self.voice and self.music)
        volumes += [1] if is_mix else [sound.volume for sound in self.sounds.values()]
        return 20 * log10(max(volumes, default=1))

    @property
    def expected_lufs(self) -> float:
        """Loudness of the finished film."""
        return self.lufs + self.volume_db

    @property
    def blocks(self) -> dict[str, Scene]:
        """Return every text by the name that messages use."""
        return {
            f"scene {index}" + (f", text {number}" if scene.texts else ""): block
            for index, scene in enumerate(self.scenes, start=1)
            for number, block in enumerate(scene.blocks, start=1)
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any], platform: Platform = PLATFORMS["all"]) -> FilmSpec:
        """Read ``film.json``. A film with a composition needs no background, font or scenes."""
        spec = build(cls, COMPOSITION_DEFAULTS | data if data.get("composition") else data, "film.json")
        problems = {name: place_problem(block, platform) for name, block in spec.blocks.items()}
        if found := [f"film.json: {name}: {problem}" for name, problem in problems.items() if problem]:
            raise SpecError(found)
        return replace(spec, scenes=tuple(scene.placed(platform) for scene in spec.scenes))

    def scaled(self, factor: float) -> FilmSpec:
        """Return the film with every position and font size multiplied, so that text stays sharp at any size."""

        def grow(value: int) -> int:
            return round(value * factor)

        scenes = tuple(
            replace(
                scene.grown(factor),
                boxes=tuple(Box(grow(box.x), grow(box.y), grow(box.w), grow(box.h), box.color) for box in scene.boxes),
                logo=Logo(grow(scene.logo.x), grow(scene.logo.y), grow(scene.logo.w)) if scene.logo else None,
                clip=scene.clip.grown(factor) if scene.clip else None,
            )
            for scene in self.scenes
        )
        return replace(self, size=(grow(self.size[0]), grow(self.size[1])), scenes=scenes)

    @property
    def fonts(self) -> dict[str, str]:
        """Map each font path to its file name inside the render directory."""
        paths = dict.fromkeys([self.font, *(block.font for block in self.blocks.values() if block.font)])
        if self.captions and self.captions.font:
            paths[self.captions.font] = None
        return {path: f"font{index}.ttf" for index, path in enumerate(paths)}


def load_spec(path: Path) -> FilmSpec:
    """Read a film. The platform in ``reel.json`` next to it moves the named places.

    A wrong platform counts as all of them, because every command reports it anyway.
    """
    name = str(read_json(path.with_name("reel.json")).get("platform"))
    return FilmSpec.from_dict(theme.apply(read_object(path), Path.cwd()), PLATFORMS.get(name, PLATFORMS["all"]))
