"""Draw docs/assets/caption-styles.png, a review sheet with every caption style of the animation library."""

from __future__ import annotations

import base64
from pathlib import Path

from reelskit.motion.access import RUNTIME_NAME
from reelskit.motion.server import serve
from reelskit.motion.spec import MotionSpec

ROOT = Path(__file__).resolve().parents[1]
LIBRARY = f"{RUNTIME_NAME}/motion.js"
PICTURE = ROOT / "docs/assets/caption-styles.png"
FONT = ROOT / "examples/assets/fonts/ArchivoBlack-Regular.ttf"
TEXT = "Każde słowo ma swój czas"
MOMENTS = (0.3, 1.1, 1.9)
CELL = (900, 330)
SCALE = 0.3
SHEET = """async ([library, font, text, moments, [width, height], scale]) => {
  const { captions, captionStyles, el } = await import(library);
  document.fonts.add(await new FontFace('Sheet', `url(data:font/ttf;base64,${font})`).load());
  document.body.innerHTML = `<style>
    body { margin: 0; background: #fff }
    section { display: grid; grid-template-columns: 110px repeat(${moments.length}, auto) }
    section { gap: 8px; padding: 8px; width: max-content; font: 14px/${height * scale}px 'Sheet'; color: #1f2328 }
    .cell { width: ${width * scale}px; height: ${height * scale}px; overflow: hidden; border-radius: 6px }
    .stage { position: relative; width: ${width}px; height: ${height}px; zoom: ${scale} }
    .stage { background: linear-gradient(100deg, #f4efe6 0 34%, #7b8a99 34% 67%, #16202b 67%) }
    .stage .caption { left: 60px; right: 60px; bottom: 75px; line-height: 1.35 }
  </style>`;
  const sheet = el(document.body, 'section');
  for (const style of Object.keys(captionStyles)) {
    el(sheet, 'div', style);
    for (const moment of moments) {
      const stage = el(el(sheet, 'div.cell'), 'div.stage');
      captions(stage, [{ start: 0, end: 2.4, text }], { style })(moment);
    }
  }
}"""


def draw() -> bytes:
    """Return the sheet as a PNG file: a row for each style and a column for each moment."""
    from playwright.sync_api import sync_playwright

    font = base64.b64encode(FONT.read_bytes()).decode()
    with serve(ROOT, MotionSpec(LIBRARY, 1)) as address, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            page = browser.new_page(device_scale_factor=2)
            page.goto(f"{address}/{LIBRARY}")
            page.evaluate(SHEET, [f"/{LIBRARY}", font, TEXT, MOMENTS, CELL, SCALE])
            return page.locator("section").screenshot()
        finally:
            browser.close()


if __name__ == "__main__":
    PICTURE.write_bytes(draw())
    print(f"saved {PICTURE.relative_to(ROOT).as_posix()}")
