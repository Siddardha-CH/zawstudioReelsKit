---
name: reel-store-assets
description: >-
  Manages shared assets in work/assets (fonts, music, photos, video, animations, logos, texts) and their manifest.
  Use when the user adds a file to the project, asks about a font or music license, wants to verify SHA-256 sums or asks
  where assets are stored.
---

# Store assets

Shared files live in `work/assets/<folder>/` and are listed in `work/assets/manifest.json`.
Files of one reel belong in `work/projects/<slug>/assets/` and its footage in `work/projects/<slug>/video/`.
The whole `work/` folder is private. Details: `docs/architecture/09-store-assets.md`.

## Steps

1. Choose the kind: `animation`, `brand`, `font`, `music`, `photo`, `video` or `copy`.
2. Put the file in `animations/`, `brand/`, `fonts/`, `music/`, `photos/`, `video/` or `copy/`.
3. Run `reels assets scan` to build the entries with SHA-256 sums. If it prints `[WARN] skipped`, move that file to the
   folder it names and scan again: a skipped file has no entry, so nothing checks its license.
4. Fill in `license` (name and link) and `source` in the manifest. Animations, fonts, music, photos and video require a license.
   Add `author` when the license asks for a credit, because `reels credits` writes it from there.
5. Run `reels assets verify`. It must print `[OK]`.

After you rename, move or delete a file, run `reels assets scan` again. The entry follows the content of the file and keeps its license, source, tags and id.
Read every `[WARN]`: an entry without a file stays in the manifest, and only the user decides whether to delete it.
To find duplicate and unused files, run `reels assets report`, show the user the lists and never delete a file on your own.

## Rules

- Do not save files outside `work/` and do not use paths with `..`. The code rejects them.
- Never force anything from `work/` into git. `reels ci` guards this.
- Fonts: prefer the OFL, e.g. from Google Fonts. System fonts such as Arial and Calibri have a Microsoft license and must not be published with the project.
- Music: check the right to publish on the platforms. "Free to download" does not mean commercial use.
- Keep client content and personal data out of the manifest.
