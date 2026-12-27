---
name: reel-promo-film
description: >-
  Leads a complete 9:16 promo film (brand, website, services) from brand analysis to a finished MP4 with animation and
  original music. Use when the user mentions a promo film, website showcase, service ad, teaser or a social media film.
---

# Promo film

Goal: a film that convinces and looks like the brand. This skill joins the others into one process.

A film that shows how to do one task in an app or on a website follows `reel-product-demo`.

## Steps

1. **Brand.** Open the website and note colors, fonts, tone, services, numbers and the call to action. Mark gaps as `[to be completed]`.
2. **Project.** Run `reels init <slug>` if the folder does not exist, then fill in `brief.md` (`reel-brief`). The new project holds a sample film to replace.
3. **Hook and time grid:** `reel-hook-writer` for the opening line, then `reel-hook-pacing`.
4. **Sound:** `reel-sound-design`. It comes before the picture because it sets the cuts.
5. **Picture:** `reel-motion-design`, and `reel-transitions-typography` for joining scenes.
6. **Check:** `reels check work/projects/<slug>` and `reels frames work/projects/<slug>`.
7. **Settings:** `reel-render-settings`. A brand film is usually best at 30 fps.
8. **Render:** `reels render work/projects/<slug>`. The result is in `work/projects/<slug>/out/`.
   For a 4:5, 1:1 or 16:9 version add `--ratio`, described in `reel-render-settings`.
9. **Review:** `reel-quality-review`. Fix serious flaws before showing the film.

## Sample `data/motion.json`

```json
{
  "page": "work/projects/<slug>/film/index.html",
  "score": "work/projects/<slug>/film/score.py",
  "duration": 29.5,
  "shutter": 0.5
}
```

A simple text film can still use `data/film.json`, described in `docs/architecture/02-pipeline.md`. `reels schema film.json` prints all its fields with their limits. Delete `data/motion.json` then, because it is rendered first.

## Rules

- Never invent services, prices, numbers, reviews or client work.
- Show the offer in action: a website builds itself, an app opens, a logo takes shape.
- Fonts, photos and music have a known source and license (`reel-store-assets`).
- The film is a version for approval. Publish or send nothing without the owner's explicit consent.
- Render a film for the client with `--keep`, and save the feedback with `reels versions work/projects/<slug> --note "client liked the ending"`, so that you can return to a version.
