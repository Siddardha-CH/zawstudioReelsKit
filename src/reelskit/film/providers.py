from __future__ import annotations

import shutil
from pathlib import Path
from typing import Protocol

from reelskit.delivery.profiles import Quality, Size
from reelskit.delivery.timing import Span
from reelskit.film import ffmpeg, hyperframes
from reelskit.film.soundtrack import SoundReport
from reelskit.film.spec import FilmSpec


class RenderProvider(Protocol):
    """Backend that turns a film spec into an MP4 file. ``setup`` says how to install its program.

    ``on_sound`` gets the sound of the film before the first frame is drawn, or None for a film without its own sound.
    """

    name: str
    setup: str

    def available(self) -> bool: ...

    def render(
        self,
        spec: FilmSpec,
        root: Path,
        out: Path,
        size: Size,
        quality: Quality,
        span: Span | None = None,
        on_sound: SoundReport | None = None,
    ) -> Path: ...

    def still(self, spec: FilmSpec, root: Path, frame: Span, out: Path, size: Size) -> Path: ...

    def stills(self, spec: FilmSpec, root: Path, frames: list[int], folder: Path) -> list[Path]: ...


class FfmpegProvider:
    name = "ffmpeg"
    setup = "`reels doctor` shows the command that installs ffmpeg"

    def available(self) -> bool:
        return shutil.which("ffmpeg") is not None

    def render(
        self,
        spec: FilmSpec,
        root: Path,
        out: Path,
        size: Size,
        quality: Quality,
        span: Span | None = None,
        on_sound: SoundReport | None = None,
    ) -> Path:
        return ffmpeg.render(spec, root, out, size, quality, span, on_sound)

    def still(self, spec: FilmSpec, root: Path, frame: Span, out: Path, size: Size) -> Path:
        return ffmpeg.still(spec, root, frame, out, size)

    def stills(self, spec: FilmSpec, root: Path, frames: list[int], folder: Path) -> list[Path]:
        return ffmpeg.stills(spec, root, frames, folder)


class HyperframesProvider:
    name = "hyperframes"
    setup = f"install Node.js 22.19 or newer, then run: {hyperframes.INSTALL}"

    def available(self) -> bool:
        return all(map(shutil.which, (hyperframes.PROGRAM, "ffmpeg", "ffprobe")))

    def render(
        self,
        spec: FilmSpec,
        root: Path,
        out: Path,
        size: Size,
        quality: Quality,
        span: Span | None = None,
        on_sound: SoundReport | None = None,
    ) -> Path:
        if on_sound is not None:
            raise ValueError("--stems does not work with a composition, because HyperFrames gives one finished sound")
        return hyperframes.render(spec, root, out, size, quality, span)

    def still(self, spec: FilmSpec, root: Path, frame: Span, out: Path, size: Size) -> Path:
        return hyperframes.still(spec, root, frame, out, size)

    def stills(self, spec: FilmSpec, root: Path, frames: list[int], folder: Path) -> list[Path]:
        return hyperframes.stills(spec, root, frames, folder)


PROVIDERS: dict[str, RenderProvider] = {
    provider.name: provider for provider in (FfmpegProvider(), HyperframesProvider())
}


def get_provider(name: str) -> RenderProvider:
    if name not in PROVIDERS:
        raise ValueError(f"unknown provider '{name}'. Available: {', '.join(sorted(PROVIDERS))}")
    return PROVIDERS[name]


def require_provider(name: str) -> RenderProvider:
    """Return a provider whose programs are installed."""
    provider = get_provider(name)
    if not provider.available():
        raise RuntimeError(f"provider {provider.name} is not available on this computer: {provider.setup}")
    return provider
