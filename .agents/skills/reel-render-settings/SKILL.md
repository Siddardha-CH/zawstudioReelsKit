---
name: reel-render-settings
description: >-
  Chooses fps, resolution and render quality from the content, footage and platform, and explains the choice. Use before every
  render, and when the user asks about 30 or 60 fps, 4K, file size, a faster preview, a 4:5, 1:1 or 16:9 version, or footage
  that looks choppy or soft.
---

# Render settings

Goal: settings that fit the film, with a reason the user understands. The user has the last word.

## Steps

1. Set `content` and `platform` in `data/reel.json`. `reels profiles` lists the choices and the limits of every platform. `all` means only
   Instagram, TikTok and YouTube, so name any other platform.
2. Copy the footage to `video/` first, because the recommendation measures it.
3. Run `reels recommend work/projects/<slug>` and tell the user the result, the reason and every note.
4. Preview with `reels render work/projects/<slug> --quality draft --out work/projects/<slug>/out/draft.mp4`.
5. Render with the agreed settings. To change one, pass `--fps`, `--size` or `--quality`.
   For more than one platform use `reels export work/projects/<slug> --platform instagram,x`, which picks the settings for each of them.

## Other shapes

9:16 is the default. For a feed or a website the same film also renders as `--ratio 4:5`, `1:1` or `16:9`.

1. Run `reels check work/projects/<slug> --ratio all`. Add `--deep` for an animated film.
2. Correct the named scenes: `ratios` in `film.json`, or `film.ratio` and CSS in the page of an animated film. Never copy the project.
3. Look at `reels frames work/projects/<slug> --ratio 4:5 --zones`, then render with the same `--ratio`.

## Rules

- 60 fps is for games, sport, screen recordings and very fast graphics. 30 fps is for adverts, people talking and most reels.
- Never choose 60 fps because it sounds better. An advert at 60 fps can look like a video game.
- Never promise smoother motion from 30 fps footage, or more detail from a small recording.
- 4K makes sense only with 4K footage and a platform that uses it.
- When the user asks why a setting was chosen, explain it. Do not change the film.
- To compare two versions, render each to its own `--out` file. Keep the approved film.
- `master` is an archive copy. Publish `standard`.

## Common mistakes

| Symptom | Cause |
|---|---|
| your setting is ignored | `fps` in `motion.json` wins over `reel.json`, and both win over `reels.toml`; `reels config <folder>` shows the source |
| 60 fps film looks choppy | the recording repeats frames; `reels recommend` names the clip |
| footage looks soft | a landscape clip was enlarged; show it in a frame instead of full screen, in `film.json` with `"fit": "contain"` and `"fill": "blur"` |
| `[WARN]` names a clip | the file cannot be read and did not count; copy it again and repeat `reels recommend` |
| `[WARN]` says that the limits were read long ago | update the kit, or read the sources that `reels profiles` names; never guess a limit |
| 3D looks soft in 4K | the page does not call `renderer.setPixelRatio(devicePixelRatio)` |
