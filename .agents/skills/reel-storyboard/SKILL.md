---
name: reel-storyboard
description: >-
  Lays out a 9:16 reel as a table of scenes with time, shot, on-screen text and sound. Use after the brief is approved, when
  the user says "storyboard", "script", "plan the shots" or "what is on screen".
---

# Reel storyboard

A storyboard is a list of timed scenes. Every scene has one job.

## Scene format

| Time | Shot | On-screen text | Sound |
|---|---|---|---|
| 0:00–0:03 | close-up of the product | "It starts with..." | music enters on the beat |

## Rules

- **The first 2 to 3 seconds** show the topic. Do not start with a logo or a long intro.
- **The opening line** chosen with `reel-hook-writer` stands word for word in the first row, and its payoff keeps a row of its own.
- **Something changes every 2 to 4 seconds:** the shot, the text or the direction of movement.
- **On-screen text** stays in the safe area (`reel-safe-margins`), with a few words per line at most.
- **Tone and content** come from the brief. Do not add promises the user did not make.
- **Materials:** mark each shot as the user's footage or a graphic to create. Do not assume that footage exists. For recordings in `video/` run `reels footage <folder>` and choose the moments on its contact sheet. Its grades rate only the picture and the sound, so look at the content yourself.
- **Length:** scene times add up to the length from the brief, within 1 s.

## Approval

Show the table and ask whether to change anything. Save the approved table in `brief.md`, below the answers. Move to animation and editing only after approval.
