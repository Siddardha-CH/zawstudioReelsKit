---
name: reel-publish-copy
description: >-
  Writes the publishing copy for a reel: caption, hashtags, alternative text and a cover idea. Use when the user says
  "caption for the reel", "hashtags" or "post copy". Never publishes anything itself.
---

# Publishing copy

## Rules

- **Never publish or send anything yourself.** Publishing needs the user's explicit consent in this conversation.
- **Never invent numbers, quotes, client reviews or results.** Use only facts from the brief.
- **Write in the tone from the brief** and in the language of the audience. Keep the author's voice.
- **Attribution:** when the reel uses someone's material, music or photos, credit the author. Run `reels credits work/projects/<slug>`,
  copy its line to the caption and show the user every `[WARN]`. Add `--own` only when the user confirms that they made the files it names.
- **Accessibility:** add a short text description of what can be seen and heard.

## Contents

1. Caption of 1 to 3 sentences, with a first line that grabs attention.
2. 3 to 5 hashtags related to the topic, without unrelated popular tags.
3. Alternative text for blind and low-vision people.
4. Cover: `reels cover work/projects/<slug> --at <second> --grid` saves a frame from the film and its 3:4 crop from the
   profile grid. Choose a moment with a short text that stays readable in both.
5. Moving preview for a README, an e-mail or a pull request, when the user asks for one:
   `reels preview-image work/projects/<slug> --from <second> --to <second>` saves a looped GIF below 5 MB.

## Approval

Show the copy in one block and ask whether to save it as `publish.md` in the project. A text for one platform only goes to `publish.<platform>.md`, for example `publish.tiktok.md`.

`reels export work/projects/<slug> --platform instagram,tiktok,youtube` then puts the film, the cover, the captions and this text in one folder for each platform.
It uploads nothing. Publishing on a platform is a separate decision.
