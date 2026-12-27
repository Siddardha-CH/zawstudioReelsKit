---
name: reel-safe-margins
description: >-
  Guards the safe area of a 1080 x 1920 frame: 130 px on the left and right, and the top and bottom that apps cover. Checks the
  project with `reels check`. Use before every review sheet or render, and when the user mentions margins, cropping, text near
  the edge or text hidden by the app.
---

# Safe margins

## Rule

No graphic, text or caption may be closer than **130 px** to the left or right edge. The safe area runs from x 130 to 950.

Phones crop about 90 px on each side, so a label that starts 20 px from the edge is cut in half. 130 px adds a reserve.

Apps draw their buttons and descriptions over the top and bottom of the video. Titles, captions and logos stay in the free height:

| `platform` in `reel.json` | Free height |
|---|---|
| `instagram`, `facebook` | y 269 to 1248 |
| `tiktok` | y 240 to 1260 |
| `youtube`, `all`, `linkedin`, `x`, `threads` | y 288 to 1248 |
| `pinterest` | y 270 to 1130, x 130 to 885 |
| `snapchat` | y 192 to 1248, x 130 to 918 |

LinkedIn, X and Threads publish no zones. Say so, and ask the user to look at the film in the app.

For a film in 4:5, 1:1 or 16:9 the free height is y 130 to 963, 828 and 950. In 16:9 the safe area runs from x 130 to 1790.

## Checking

1. List the frame elements in `data/reel.json` under `elements` with `name`, `x`, `width`, `y` and `height` in pixels.
   Leave out `y` and `height` for backgrounds that may go under the interface.
2. Run `reels check work/projects/<slug>`.
3. Fix every reported violation or explain the exception in `brief.md`.
4. In an animated film run `reels check work/projects/<slug> --deep`, which finds text that stays outside the safe area for half a
   second, and give `data-decor` only to elements that are decoration.
5. Run `reels frames work/projects/<slug> --zones` as well and look for pictures and canvas text in the shaded places.

Add `--ratio all` to the commands of step 2 and 4 when the user wants the film in more than one shape, and `--ratio 4:5` to step 5.

## Exceptions

- Objects may leave the area for a moment during a camera move.
- Faces and hands in footage should stay inside where possible.

## Before the render

Look at the review sheet cropped by 90 px on each side. If something disappears or is cut, correct the layout.
