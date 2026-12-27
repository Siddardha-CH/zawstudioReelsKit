"""Sound of every role of a film in its own file, for another program or for an app that adds its own music."""

from __future__ import annotations

import subprocess
import tempfile
from collections.abc import Iterator, Sequence
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from reelskit.delivery.output import replacing
from reelskit.film.clips import CLIP
from reelskit.film.ducking import PEAK_RESERVE_DB
from reelskit.film.soundtrack import SAMPLE_RATE, Track, limited, save_sound, together
from reelskit.film.spec import MUSIC, TRACK_ROLES
from reelskit.sound.loudness import TRUE_PEAK_DB

FILM_WITHOUT_MUSIC = "no-music"
ROLES = (*TRACK_ROLES, CLIP)


def stem_files(film: Path) -> dict[str, Path]:
    """Return every file that ``Stems`` can write next to a film."""
    files = {role: film.with_name(f"{film.stem}.{role}.wav") for role in ROLES}
    return files | {FILM_WITHOUT_MUSIC: film.with_name(f"{film.stem}.{FILM_WITHOUT_MUSIC}.mp4")}


def _sources(track: Track | None) -> tuple[Track, ...]:
    if track is None:
        raise ValueError("the film has no sound of its own, so there are no stems to save. Render it without --stems")
    found = track.sources or (track,)
    if any(source.role not in ROLES for source in found):
        raise ValueError(
            "compose() returns one finished sound, so there are no stems to save. Return a dictionary with a sound "
            'for each role: {"voice": ..., "music": ..., "effect": ...}'
        )
    return found


@dataclass
class Stems:
    """Sound files that wait for the end of a render. Together they give the mix before its limiter."""

    files: dict[str, Path]
    samples: int
    folder: Path
    unfinished: ExitStack
    saved: list[str] = field(default_factory=list)
    others: Path | None = None
    copy: Path | None = None

    def save(self, track: Track | None) -> None:
        """Save the sound of each role, exactly as long as the film."""
        sources = _sources(track)
        for role in ROLES:
            self._write([source for source in sources if source.role == role], role)
        if MUSIC in self.saved:
            self.copy = self._file(FILM_WITHOUT_MUSIC)
            if others := [source for source in sources if source.role != MUSIC]:
                self.others = self.folder / "others.wav"
                self._save_sum(others, self.others)

    def save_film(self, film: Path) -> None:
        """Copy the picture of the finished film and give it the sound without the music."""
        if self.copy is None:
            return
        command = ["ffmpeg", "-y", "-v", "error", "-i", str(film)]
        if self.others is not None:
            command += ["-i", str(self.others), "-map", "1:a:0", "-af", limited(TRUE_PEAK_DB - PEAK_RESERVE_DB)]
            command += ["-c:a", "aac", "-b:a", "320k", "-ar", str(SAMPLE_RATE)]
        command += ["-map", "0:v:0", "-c:v", "copy", "-movflags", "+faststart", str(self.copy)]
        result = subprocess.run(
            command, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False
        )
        if result.returncode != 0:
            raise RuntimeError(f"ffmpeg failed: {result.stderr[-400:]}")

    def _write(self, sources: Sequence[Track], role: str) -> None:
        if sources:
            self._save_sum(sources, self._file(role))

    def _file(self, name: str) -> Path:
        self.saved.append(name)
        return self.unfinished.enter_context(replacing(self.files[name]))

    def _save_sum(self, sources: Sequence[Track], out: Path) -> None:
        inputs, sound = together(sources)
        length = f"apad=whole_len={self.samples},atrim=end_sample={self.samples}"
        form = f"aresample={SAMPLE_RATE},aformat=channel_layouts=stereo"
        save_sound([*inputs, "-filter_complex", f"{sound},{form},{length}"], out)


@contextmanager
def saving(film: Path, files: dict[str, Path], duration: float) -> Iterator[Stems]:
    """Collect the stems of a film during its render. No file gets its name before the render ended well."""
    with tempfile.TemporaryDirectory(prefix="reels-stems-") as folder, ExitStack() as unfinished:
        stems = Stems(files, round(duration * SAMPLE_RATE), Path(folder), unfinished)
        yield stems
        stems.save_film(film)
