---
name: reel-motion-design
description: >-
  Builds advanced reel animation in HTML, CSS, SVG and WebGL (Three.js) and renders it with the motion engine, with motion
  blur. Use when the user wants animation, 3D effects, camera moves, motion design or high-end editing instead of
  plain text cards.
---

# Motion design

Goal: a film where everything has weight, depth and a reason to move.

## Project files

| File | Role |
|---|---|
| `data/motion.json` | film page, length, soundtrack |
| `film/index.html` | entry page that imports `motion` from `/@reelskit/motion.js` |
| `film/scenes/*.js` | scenes: `{ root, from, to, update(local, t) }` |
| `film/score.py` | music with a `compose()` function |

`reels init <slug>` creates these files with a working sample film (without `score.py`). Replace its scene with your own. For a finished film with five scenes, music and captions, see `examples/animated-film/`.

## Steps

1. Take the time grid from `reel-hook-pacing`, and the colors and fonts from the brand. Do not choose your own.
   With `work/assets/brand/theme.json` write its variables, such as `var(--brand-accent)`, instead of the values.
2. Name one main movement per scene. Everything else supports it and is smaller.
3. Write each scene as a **pure function of time**. Forbidden: `Date.now`, `Math.random`, `requestAnimationFrame` and CSS transitions.
   `@keyframes` and `element.animate()` are allowed, because `createFilm` moves them from the start of their scene. Use `random(seed)` for randomness and `wobble(t, seed)` for camera drift.
4. Compose movement from ready blocks:

   | Block | Use |
   |---|---|
   | `tween(t, at, duration, ease.expoOut)` | entrance: fast start, soft landing |
   | `spring(t, at)` | an object with mass and a slight overshoot |
   | `tween(t, at, springs.snappy.settle, springs.snappy)` | a named spring: `soft`, `snappy`, `bouncy` or `heavy` |
   | `bezier(x1, y1, x2, y2)`, `steps(count)`, `linear(text)` | a curve copied from a design tool or CSS, in place of `ease` |
   | `pulse(t, at, decay)` | hit on the beat: scale, flash, shake |
   | `track(t, keys)` | camera path through several points |
   | `split` and `reveal` | letters rising from a mask |
   | `sequence(parts)` | start and end of named parts, so one new length moves all later ones |
   | `stagger(count, { each, from })` | delays of a list, grid or letters from the start, end, center or in a random order |
   | `cue(at, 'whoosh', { strength })` | the sound of a movement, called while the page loads, see the skill `reel-sound-design` |
   | `clip(parent, file, { at, from, duration, speed, stabilize })` | a video inside the film, `stabilize: true` for a shaky one, see `docs/architecture/03-providers.md` |
   | `lottie(parent, file, { at, speed, loop })` | a `.lottie` or `.json` animation from a designer. The user adds the player, see `docs/architecture/03-providers.md` |

   Keep the parts in `data/timeline.json` when the score needs the same times, as `docs/architecture/02-pipeline.md` shows.

5. Build depth: background, middle and foreground move at different speeds. The camera never stops completely.
6. Look at frames with `reels frames work/projects/<slug> --at 0.2 0.8 1.6` and fix problems before the render.
7. Render with `reels render work/projects/<slug> --workers 6`.

## Rules

- Entrances take 0.3 to 0.6 s (`expoOut`), exits 0.15 to 0.3 s (`ease.in`). Linear motion is only for the camera and tickers.
- Choose a spring by the weight of the object: `snappy` for labels and buttons, `heavy` for large objects, `soft` for backgrounds and cards, `bouncy` for at most one playful element in a scene.
  Use `bezier` or `linear` when the brand has its own curve, and `steps` for typing or a stop-motion look. All curves are drawn in `docs/architecture/03-providers.md`.
- Elements of a group start 0.02 to 0.06 s apart, never all at once.
- Flash, shake and color split only on strong hits, fading in under 0.2 s.
- No more than three full flashes per second, for viewers sensitive to light.
- Text and key elements stay between x 130 and 950 px (`reel-safe-margins`).
- Set the same length in `duration_s` of `reel.json`, `duration` of `motion.json` and `createFilm`. A `[WARN]` about different film lengths names the places to correct.
- Leave `fps` and `samples` out of `motion.json`. `reel-render-settings` chooses them, and `--quality draft` gives a fast preview.
- Keep fonts, photos and scripts in the project. An internet address in the page stops the render, and `allow_network` in `motion.json` is only for a user who asks for it.
- A name, price or date that differs between versions goes into `params` of `motion.json`, and the page reads `film.params.price`. `--set price=49` then renders another version, and `reels batch work/projects/<slug> offers.csv` one film for each row of a table (`docs/architecture/02-pipeline.md`). More than ten films can take hours, so ask the user before you add `--yes`.
- Three.js: call `renderer.setPixelRatio(devicePixelRatio)`, so that 3D stays sharp in 4K.
- **Logo:** keep the flat mark in its own colors. Move the camera, light or background, not the shape. Avoid thick extrusion, glossy or
  glowing material, colored side lights, endless swinging and light streaks. They look like a cheap ad.
- A shake reveals the frame edges, so scale the scene up with the strength of the hit.

## Common mistakes

| Symptom | Cause |
|---|---|
| frames jump at random | a scene remembers state from the previous frame |
| it looks like a slideshow | only text moves while the background and camera stand still |
| it looks cheap | everything has the same speed and the same entrance |
| missing font or photo | the file was not loaded before `createFilm` |
