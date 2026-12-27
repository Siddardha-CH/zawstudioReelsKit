"""Description, limits and allowed values of each field, written as keywords of JSON Schema.

The types come from the dataclasses. Only what an editor can check in one field stands here. Rules between two fields,
or between a field and a file, belong to ``reels check``.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from reelskit.delivery import picture_check
from reelskit.delivery.profiles import AUTO, CONTENT, PLATFORMS, QUALITIES, RATIOS, SIZES
from reelskit.film.clip_fill import FILLS
from reelskit.film.layout import ALIGNMENTS, PLACES, Position, TextBlock
from reelskit.film.providers import PROVIDERS
from reelskit.film.spec import (
    CLIP_FITS,
    TRACK_ROLES,
    Audio,
    Box,
    CaptionPosition,
    Captions,
    Clip,
    FilmSpec,
    Logo,
    Scene,
    ScenePosition,
    SoundTrack,
)
from reelskit.motion.spec import MotionSpec
from reelskit.motion.timeline import TimelineFile
from reelskit.project.captions import Caption, CaptionFile, Word
from reelskit.project.config import ReelConfig
from reelskit.project.margins import Element
from reelskit.standards import (
    DUCK_DB,
    FRAME_RATES,
    LAYOUT_SIZE,
    MAX_DUCK_DB,
    MAX_DURATION_S,
    MAX_LINE_HEIGHT,
    MAX_LUFS,
    MAX_TEXT_SIZE,
    MIN_DURATION_S,
    MIN_LINE_HEIGHT,
    MIN_LUFS,
    MIN_TEXT_SIZE,
    SAFE_MARGIN,
)

type Schema = dict[str, Any]

_RUN_FOLDER = "path from the folder where you run reels"
_NOT_EMPTY: Schema = {"pattern": r"\S", "patternErrorMessage": "The text cannot be empty."}
_WIDTH, _HEIGHT = LAYOUT_SIZE
_WIDEST, _HIGHEST = (max(sides) for sides in zip(*(ratio.layout for ratio in RATIOS.values()), strict=True))
_ACROSS: Schema = {"minimum": 0, "maximum": _WIDEST}
_DOWN: Schema = {"minimum": 0, "maximum": _HIGHEST}
_LENGTH: Schema = {"type": "number", "minimum": MIN_DURATION_S, "maximum": MAX_DURATION_S}
_SECONDS: Schema = {"type": "number", "minimum": 0}
_COLOR: Schema = {
    "pattern": r"^(#[0-9A-Fa-f]{6}|brand\..+)$",
    "patternErrorMessage": "Write #RRGGBB, such as #FFFFFF, or a brand color, such as brand.paper.",
}
_BRAND: Schema = {"type": "string", "pattern": r"^brand\."}
_TEXT_SIZE: Schema = {
    "anyOf": [{"type": "integer", "minimum": MIN_TEXT_SIZE, "maximum": MAX_TEXT_SIZE}, _BRAND],
}
_LOUDNESS = {"minimum": MIN_LUFS, "maximum": MAX_LUFS}


def _about(text: str, *limits: Mapping[str, Any], **keywords: Any) -> Schema:
    """Join a description with its keywords. ``default=None`` hides a default that depends on something else."""
    rule: Schema = {"description": text}
    for limit in (*limits, keywords):
        rule |= limit
    return rule


def _choice(values: Mapping[str, str]) -> Schema:
    """Allow only these names. VS Code shows the text of each one next to it."""
    return {"enum": list(values), "enumDescriptions": list(values.values())}


def _ending(ending: str) -> Schema:
    """Ask for a file name with this ending in small or capital letters."""
    letters = "".join(f"[{letter.upper()}{letter}]" for letter in ending)
    return {"pattern": rf"\.{letters}$", "patternErrorMessage": f"The name of the file must end with .{ending}."}


def _fps(choices: Iterable[str | int]) -> Schema:
    return {"enum": list(choices), "default": None}


_SIZES = [AUTO, *SIZES, *([size.width, size.height] for size in SIZES.values())]
_CONTENT = {AUTO: "the recommendation follows your footage"} | {
    name: content.reason for name, content in CONTENT.items()
}

FIELDS: dict[type, dict[str, Schema]] = {
    ReelConfig: {
        "slug": _about("Name of the project folder."),
        "format": _about("Shape of the picture that commands use without --ratio.", enum=list(RATIOS)),
        "resolution": _about("Output size: a name, or its width and height in px.", enum=_SIZES),
        "fps": _about("Frames per second. auto takes the recommendation.", _fps((AUTO, *FRAME_RATES))),
        "duration_s": _about("Planned length of the film in seconds.", _LENGTH),
        "elements": _about("Important parts of the picture, checked against the safe margins."),
        "content": _about("Kind of film. It decides the recommended frame rate.", _choice(_CONTENT)),
        "platform": _about("Where the film goes. It decides the covered zones.", enum=list(PLATFORMS), default=None),
        "quality": _about(
            "Effort of the render.", _choice({name: item.purpose for name, item in QUALITIES.items()}), default=None
        ),
        "keep_versions": _about("true saves every finished film as a version of its own."),
        "loop": _about("true checks after each full render if the film loops smoothly.", type="boolean"),
        "lines": _about("Texts of the film, a note for you and your agent. No command reads it."),
        "allowed_parts": _about("Black, frozen or silent parts that belong in the film."),
        "target_lufs": _about("Loudness target of the film in LUFS.", _LOUDNESS, type=["number", "null"]),
        "loudness_lufs": _about(
            "Older versions wrote this number.",
            default=None,
            deprecationMessage="No command reads loudness_lufs. The target is target_lufs here or in the film file.",
        ),
    },
    Element: {
        "name": _about("Name that messages use."),
        "x": _about("Left edge in px.", minimum=SAFE_MARGIN, maximum=_WIDEST - SAFE_MARGIN),
        "width": _about("Width in px.", minimum=0, maximum=_WIDEST - 2 * SAFE_MARGIN),
        "y": _about("Top edge in px, only together with height."),
        "height": _about("Height in px, only together with y.", minimum=0),
    },
    picture_check.Part: {
        "kind": _about("What the check may ignore here.", _choice(picture_check.TITLES)),
        "start": _about("Start in seconds.", minimum=0),
        "end": _about("End in seconds, later than start.", exclusiveMinimum=0),
    },
    MotionSpec: {
        "page": _about(f"HTML page of the film, {_RUN_FOLDER}."),
        "duration": _about("Length of the film in seconds.", _LENGTH),
        "score": _about(f"Python file with a compose() function that returns the sound, {_RUN_FOLDER}.", _ending("py")),
        "width": _about("Width of the page layout in px.", enum=[_WIDTH]),
        "height": _about("Height of the page layout in px.", enum=[_HEIGHT]),
        "fps": _about("Frames per second. Without it reel.json or the recommendation decides.", _fps(FRAME_RATES)),
        "samples": _about(
            "Pictures per frame that make the motion blur. Without it the quality decides.", minimum=1, default=None
        ),
        "shutter": _about("Part of each frame with an open shutter. More of it blurs more.", minimum=0, maximum=1),
        "target_lufs": _about("Loudness target of the film in LUFS.", _LOUDNESS),
        "audio_lufs": _about("Older name of target_lufs.", _LOUDNESS),
        "allow_network": _about("Addresses outside the film that the page may use, such as https://example.com."),
        "allow_folders": _about(f"Folders outside the project that the page may read, each a {_RUN_FOLDER}."),
    },
    FilmSpec: {
        "duration_s": _about("Length of the film in seconds.", _LENGTH),
        "size": _about(
            "Layout in which the positions are written. Choose the output size with --size.",
            enum=[list(ratio.layout) for ratio in RATIOS.values()],
        ),
        "background": _about("Background color as #RRGGBB or a brand color such as brand.paper.", _COLOR),
        "font": _about(f"Font file, {_RUN_FOLDER}, or a brand font such as brand.title."),
        "scenes": _about("Parts of the film with their texts."),
        "fps": _about("Frames per second. Without it reel.json or the recommendation decides.", _fps(FRAME_RATES)),
        "provider": _about("Program that draws the film.", enum=list(PROVIDERS)),
        "target_lufs": _about("Loudness target of the film in LUFS.", _LOUDNESS),
        "audio_lufs": _about("Older name of target_lufs.", _LOUDNESS),
        "logo": _about(f"Picture of the logo, {_RUN_FOLDER}, or a brand logo such as brand.logo."),
        "audio": _about("Your own music or voice. Use voice and music for both together."),
        "captions": _about("Captions shown over the film."),
        "voice": _about("Voice, with music under it."),
        "music": _about("Music under the voice."),
        "duck_db": _about(
            f"How much the music gets quieter while the voice speaks, in dB. Without it {DUCK_DB:g}.",
            minimum=0,
            maximum=MAX_DUCK_DB,
        ),
        "tracks": _about("Sounds that start at their own times: voices, music and effects."),
        "composition": _about(f"index.html of a HyperFrames project, {_RUN_FOLDER}.", _ending("html")),
    },
    TextBlock: {
        "text": _about(r"Text on the screen. \n starts a new line.", _NOT_EMPTY),
        "start": _about("Moment in seconds when this text appears. Without it the start of the scene.", minimum=0),
        "size": _about("Font size in px or a brand size such as brand.headline.", _TEXT_SIZE),
        "color": _about("Text color as #RRGGBB or a brand color such as brand.paper.", _COLOR),
        "y": _about("Top of the text in px. Use y or place, not both.", _DOWN),
        "place": _about("Named height of the text. Use place or y, not both.", enum=list(PLACES)),
        "align": _about("Side of the frame that the lines start from.", enum=list(ALIGNMENTS)),
        "line_height": _about(
            "Distance from line to line as a multiple of size.", minimum=MIN_LINE_HEIGHT, maximum=MAX_LINE_HEIGHT
        ),
        "fade_s": _about(
            "Seconds to fade in, and the same to fade out, or a brand duration such as brand.fade.",
            anyOf=[{"type": "number", "minimum": 0, "maximum": MAX_DURATION_S}, _BRAND],
        ),
        "font": _about(f"Font file of this text, {_RUN_FOLDER}, or a brand font. Without it the font of the film."),
        "ratios": _about("Size and place of this text in another shape, such as 1:1."),
    },
    Scene: {
        "name": _about("Name that a sound uses to follow this scene. It is never shown."),
        "start": _about("Start of the scene in seconds.", minimum=0),
        "end": _about("End of the scene in seconds, later than start.", exclusiveMinimum=0, maximum=MAX_DURATION_S),
        "text": _about(r"Text on the screen. \n starts a new line. Only a scene with a clip can go without it."),
        "texts": _about("Several texts instead of text, each with its own place and look."),
        "boxes": _about("Colored boxes behind the texts."),
        "logo": _about("Place of the logo in this scene."),
        "clip": _about("Your own video behind the texts."),
        "ratios": _about("Size and place of the text, the boxes and the logo in another shape, such as 1:1."),
    },
    Box: {
        "x": _about("Left edge in px.", _ACROSS),
        "y": _about("Top edge in px.", _DOWN),
        "w": _about("Width in px.", minimum=1, maximum=_WIDEST),
        "h": _about("Height in px.", minimum=1, maximum=_HIGHEST),
        "color": _about("Color as #RRGGBB or a brand color such as brand.paper.", _COLOR),
    },
    Logo: {
        "x": _about("Left edge in px.", _ACROSS),
        "y": _about("Top edge in px.", _DOWN),
        "w": _about("Width in px. The height follows the picture.", minimum=1, maximum=_WIDEST),
    },
    Clip: {
        "file": _about(f"Video file, {_RUN_FOLDER}."),
        "from_s": _about("Second of the video that the scene starts with.", minimum=0),
        "fit": _about(
            "How the video fills the frame.",
            _choice(
                dict(zip(CLIP_FITS, ("fills the frame and cuts the rest", "shows the whole picture"), strict=True))
            ),
        ),
        "volume": _about("Volume of its sound, from 0 (no sound) to 1 (full).", minimum=0, maximum=1),
        "stabilize": _about(
            "Takes the shake of the hand out: true, or a strength from 0 (not at all) to 1.",
            type=["boolean", "number"],
            minimum=0,
            maximum=1,
        ),
        "fill": _about(
            "What fills the space around the video, only with the fit contain. Without it the background of the film.",
            enum=list(FILLS),
        ),
        "fill_color": _about(
            "Color of the fill, or of the top of its gradient, as #RRGGBB or a brand color. "
            "Without it a color of the brand.",
            _COLOR,
        ),
        "fill_end_color": _about(
            "Color at the bottom of the gradient as #RRGGBB or a brand color. Without it a color of the brand.",
            _COLOR,
        ),
        "fill_image": _about(f"Picture behind the video, {_RUN_FOLDER}."),
        "y": _about("Top of the video in px, only with the fit contain. Without it the video is in the middle.", _DOWN),
    },
    Audio: {
        "file": _about(f"Sound file, {_RUN_FOLDER}."),
        "start_s": _about("Second of the sound that the film starts with.", minimum=0),
        "volume": _about("Volume, above 0 and at most 1 (full).", exclusiveMinimum=0, maximum=1),
        "fade_in_s": _about("Seconds from silence to full sound at the start.", minimum=0),
        "fade_out_s": _about("Seconds from full sound to silence at the end.", minimum=0),
    },
    SoundTrack: {
        "role": _about("What the sound is. The music gets quieter under a voice.", enum=list(TRACK_ROLES)),
        "at": _about("Second of the film when the sound starts, or seconds after the start of scene."),
        "scene": _about("Name of the scene that the sound follows. Then at counts from its start."),
    },
    Captions: {
        "file": _about(f"captions.json of the project, {_RUN_FOLDER}.", _ending("json")),
        "size": _about("Font size in px or a brand size such as brand.headline.", _TEXT_SIZE),
        "color": _about("Text color as #RRGGBB or a brand color such as brand.paper.", _COLOR),
        "y": _about("Top of the first line in px.", _DOWN),
        "font": _about(f"Font file of the captions, {_RUN_FOLDER}, or a brand font. Without it the font of the film."),
        "box_color": _about("Color of a box behind each line, as #RRGGBB or a brand color.", _COLOR),
        "ratios": _about("Size and height of the captions in another shape, such as 1:1."),
    },
    CaptionFile: {"captions": _about("Captions in the order of time.")},
    Caption: {
        "start": _about("Start in seconds.", minimum=0),
        "end": _about("End in seconds, later than start.", exclusiveMinimum=0),
        "text": _about(r"Text of the caption. \n starts a new line.", _NOT_EMPTY),
        "words": _about("Every word of the text with its start, for captions that follow the voice."),
    },
    Word: {
        "text": _about("The word as it stands in the text.", minLength=1),
        "start": _about("Start in seconds, inside the caption.", minimum=0),
    },
    TimelineFile: {
        "parts": _about(
            'Parts of the film one after another, such as ["price", 0.4, {"overlap": 0.2}].',
            items={
                "type": "array",
                "minItems": 2,
                "maxItems": 3,
                "items": [
                    _about("Name of the part.", type="string", minLength=1),
                    _about("Length in seconds.", type="number", exclusiveMinimum=0),
                    {
                        "type": "object",
                        "properties": {
                            "overlap": _about("Seconds that it starts before the end of the last part.", _SECONDS),
                            "gap": _about("Seconds of pause before it.", _SECONDS),
                        },
                        "additionalProperties": False,
                    },
                ],
            },
        )
    },
}

for _position, _whole, _names in (
    (Position, TextBlock, ("size", "y", "place", "align", "line_height")),
    (ScenePosition, Scene, ("boxes", "logo")),
    (CaptionPosition, Captions, ("size", "y")),
):
    FIELDS[_position] = {name: FIELDS[_whole][name] for name in _names}

OBJECTS: dict[type, Schema] = {
    Scene: {"anyOf": [{"required": [name]} for name in ("text", "texts", "clip")]},
    FilmSpec: {
        "required": ["duration_s"],
        "if": {"required": ["composition"], "properties": {"composition": {"type": "string", "minLength": 1}}},
        "else": {
            "required": ["size", "background", "font", "scenes"],
            "properties": {"scenes": {"minItems": 1}},
        },
    },
}
"""Rules for a whole object: a text that a scene needs, and the fields that a film without a composition needs."""
