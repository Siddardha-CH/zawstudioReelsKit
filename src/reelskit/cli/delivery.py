from __future__ import annotations

import argparse
from pathlib import Path

from reelskit.cli import console, json_data, ratio
from reelskit.cli.arguments import Commands
from reelskit.delivery.profiles import CONTENT, PLATFORMS, QUALITIES, SIZES
from reelskit.delivery.settings import Choice, recommend, resolve


def _recommend(args: argparse.Namespace) -> int:
    project: Path = args.project_dir
    if not project.is_dir():
        raise FileNotFoundError(f"no such project: {project}")
    shape = ratio.chosen(args)
    advice = recommend(project, args.content, args.platform, shape)
    for problem in advice.footage_warnings:
        console.warning(problem)
    settings = resolve(project, Choice(ratio=shape.name), advice)
    rows = [
        ("fps", str(advice.fps), str(settings.fps), settings.fps_source),
        ("size", str(advice.size), str(settings.size), settings.size_source),
    ]
    values = {"recommended": json_data.recommendation(advice), "settings": json_data.render_settings(settings)}
    console.show(console.table(("Setting", "Recommended", "Render uses", "Source"), rows), **values)
    print(f"\n{advice.fps} fps: {advice.fps_reason}.\n{advice.size.name}: {advice.size_reason}.")
    for note in (*advice.warnings, *settings.platform.conflicts(settings.size)):
        print(f"Note: {note}.")
    print("\nTo choose yourself: reels render <project> --fps 60 --size 1080p --quality standard")
    return 0


def _profiles(_: argparse.Namespace) -> int:
    content = [(item.name, "50-60" if item.smooth else "24-30", item.reason) for item in CONTENT.values()]
    sizes = [(item.name, f"{item.width} x {item.height}", f"{item.peak_mbps} Mbps") for item in SIZES.values()]
    qualities = [(item.name, str(item.crf), item.purpose) for item in QUALITIES.values()]
    platforms = [
        (
            item.name,
            _limit(item.max_width, "px"),
            _limit(item.max_mbps, "Mbps"),
            _limit(item.max_megabytes, "MB"),
            f"{item.zones.top} / {item.zones.bottom} px",
            _limit(item.target_lufs, "LUFS"),
        )
        for item in PLATFORMS.values()
    ]
    tables = (
        console.table(("Content", "fps", "Why"), content),
        console.table(("Size", "Pixels", "Peak bitrate"), sizes),
        console.table(("Quality", "CRF", "Use it for"), qualities),
        console.table(
            ("Platform", "Max width", "Max bitrate", "Max file", "Covered top / bottom", "Loudness"), platforms
        ),
    )
    values = {"content": CONTENT, "sizes": SIZES, "qualities": QUALITIES, "platforms": PLATFORMS}
    console.show("\n\n".join(tables), **values)
    return 0


def _limit(value: float | None, unit: str) -> str:
    return "not stated" if value is None else f"{value:g} {unit}"


def register(commands: Commands) -> None:
    advice = commands.add_parser("recommend", help="recommend fps and size for a project, with reasons")
    advice.add_argument("project_dir", type=Path)
    advice.add_argument("--content", choices=tuple(CONTENT), help="try another kind of film")
    advice.add_argument("--platform", choices=tuple(PLATFORMS), help="try another platform")
    ratio.add_option(advice)
    advice.set_defaults(handler=_recommend)

    profiles = commands.add_parser("profiles", help="list the content, size, quality and platform choices")
    profiles.set_defaults(handler=_profiles)
