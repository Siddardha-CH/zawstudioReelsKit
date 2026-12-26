"""Draw docs/assets/easing-curves.svg from the curves of the animation library, which run in Chromium."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from reelskit.motion.access import RUNTIME_NAME
from reelskit.motion.server import serve
from reelskit.motion.spec import MotionSpec

ROOT = Path(__file__).resolve().parents[1]
PICTURE = ROOT / "docs/assets/easing-curves.svg"
LIBRARY = f"{RUNTIME_NAME}/motion.js"
EXAMPLES = (
    ("bezier(.7, -.4, .4, 1.4)", "bezier(.7, -.4, .4, 1.4)", "cubic-bezier() in CSS"),
    ("steps(5)", "steps(5)", "steps() in CSS"),
    ("linear('linear(…)')", "linear('linear(0, 1 36%, .75 55%, 1 73%, .94 87%, 1)')", "any curve as CSS text"),
)
COLUMNS = 4
CELL = (200, 172)
GRAPH = (168, 84)
SAMPLES = 80
FRAME = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" role="img" aria-label="Easing curves">
<style>
.paper {{ fill: #ffffff }} .name {{ fill: #1f2328 }} .note {{ fill: #59636e }}
.rule {{ stroke: #d1d9e0 }} .curve {{ stroke: #0969da; stroke-width: 2 }}
@media (prefers-color-scheme: dark) {{
.paper {{ fill: #0d1117 }} .name {{ fill: #f0f6fc }} .note {{ fill: #9198a1 }}
.rule {{ stroke: #3d444d }} .curve {{ stroke: #4493f8 }}
}}
text {{ font: 11px ui-monospace, Consolas, Menlo, monospace }} path, polyline {{ fill: none }}
</style>
<rect class="paper" width="{width}" height="{height}"/>
{graphs}
</svg>
"""
GRAPH_FRAME = """<g transform="translate({x} {y})">
<text class="name" y="-50">{name}</text><text class="note" y="-35">{note}</text>
<path class="rule" d="M0 0H{width}M0 {height}H{width}"/>
<polyline class="curve" points="{points}"/>
</g>"""


@contextmanager
def library_page() -> Iterator[Any]:
    """Open a browser tab that can import the animation library, as a film page does."""
    from playwright.sync_api import sync_playwright

    with serve(ROOT, MotionSpec(LIBRARY, 1)) as address, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            page = browser.new_page()
            page.goto(f"{address}/{LIBRARY}")
            yield page
        finally:
            browser.close()


def evaluate(page: Any, code: str) -> Any:
    """Return the value of a JavaScript expression that can use every name of the library."""
    names = f"const library = await import('/{LIBRARY}');"
    result = "return new Function(...Object.keys(library), `return (${code})`)(...Object.values(library));"
    return page.evaluate(f"async (code) => {{ {names} {result} }}", code)


def _graph(index: int, name: str, note: str, values: Sequence[float]) -> str:
    row, column = divmod(index, COLUMNS)
    width, height = GRAPH
    points = " ".join(f"{i * width / SAMPLES:.1f},{(1 - value) * height:.1f}" for i, value in enumerate(values))
    x, y = column * CELL[0] + 16, row * CELL[1] + 72
    return GRAPH_FRAME.format(x=x, y=y, name=name, note=note, width=width, height=height, points=points)


def _springs(page: Any) -> list[tuple[str, str, str]]:
    """List the springs on one time axis, so that a slow one looks slow."""
    settles = dict(evaluate(page, "Object.entries(springs).map(([name, { settle }]) => [name, settle])"))
    axis = max(settles.values())
    named = [
        (f"springs.{name}", f"(p) => tween(p * {axis}, 0, {settle}, springs.{name})", f"settles in {settle:g} s")
        for name, settle in settles.items()
    ]
    return [*named, ("spring(t, at)", f"(p) => spring(p * {axis}, 0)", f"{axis:g} s, as the four springs")]


def draw() -> str:
    """Return the picture with every curve of ``ease``, every spring and one example of each function."""
    with library_page() as page:
        curves = [(f"ease.{name}", f"ease.{name}", "") for name in evaluate(page, "Object.keys(ease)")]
        curves += [*_springs(page), *EXAMPLES]
        sample = f"Array.from({{ length: {SAMPLES + 1} }}, (_, i) => (%s)(i / {SAMPLES}))"
        graphs = [_graph(i, name, note, evaluate(page, sample % code)) for i, (name, code, note) in enumerate(curves)]
    rows = -(-len(curves) // COLUMNS)
    return FRAME.format(width=COLUMNS * CELL[0], height=rows * CELL[1], graphs="\n".join(graphs))


if __name__ == "__main__":
    PICTURE.write_text(draw(), encoding="utf-8", newline="\n")
    print(f"saved {PICTURE.relative_to(ROOT).as_posix()}")
