# Analysis: szyman-reel-studio and similar projects

As of 2026-12-22. Sources: a clone of `MatSzyman/szyman-reel-studio` (branch `main`) and web search results.
The search results were read as page excerpts, not full repositories, so check stars, licenses
and update dates before making a decision.

## 1. What szyman-reel-studio contains

**In one sentence:** the repository combines an agent (Claude Code or Codex), the HyperFrames framework and GSAP to produce
vertical 9:16 reels from code instead of a video editor.

### Architecture

| Layer | Contents |
|---|---|
| Rules | `CLAUDE.md`, `AGENTS.md`, `reels/CLAUDE.md`: rendering in HyperFrames, animation in GSAP, seeded randomness, one review sheet before the render |
| Studio skills | 4 custom: `szyman-style-copy`, `szyman-karaoke-captions`, `szyman-speaker-split`, `szyman-revoice-merge` |
| External skills | 36 installed with `skills@1.11.0` from `skills-lock.json` (HyperFrames, GSAP, Higgsfield, agent tools) |
| Tools | `tools/audio` (transcription, word alignment, speaker recognition), `tools/captions` (HTML template and render), `tools/motion` (voice editing, effect synthesizer), `tools/download` (yt-dlp), `tools/sheet.py` (frame sheet), `tools/synth.py` (NumPy music) |
| Quality | CI: Python compilation, `unittest`, JSON and Node checks, actions pinned to exact SHAs |
| Repository | `CONTRIBUTING.md`, PR template, `CODEOWNERS`, MIT, `.gitignore` excluding recordings and cookies |

### Strengths

- **Rules written as code.** 130 px margin, −14 LUFS, 1080×1920, H.264 CRF 16 or 10-bit HEVC at 60 fps.
- **One review sheet instead of rating loops.** The author explicitly banned 1–10 rating loops because they used many tokens.
- **Pinned versions.** HyperFrames 0.10.46 and skills from `skills-lock.json` with checksums.
- **Documentation for agents.** A map of 40 skills with selection rules, stage order and edge cases.
- **Practical lessons in the rules**, e.g. `1.4e-05` read as 1.4 moved 11 cuts, and rubberband blurred the voice.

### Notes and risks

- **Downloading from Instagram and LinkedIn** (`tools/download`) needs session cookies. Keeping them out of the repository is right,
  but an open source project needs clear information about content rights for such a module.
- **Only one test file** (`tests/test_align_words.py`). Most tools have no tests.
- **Documentation in Polish** with code and names partly in English, which is a barrier for an international community.
- **Strong dependency on one framework** (HyperFrames in a specific version). An API change means reviewing many files.
- **The `reels/` folder is empty** (`_(none yet)_`), so the repository shows no finished example.
- **Heavy dependencies** (PyTorch, faster-whisper) of several GB. They are optional (`requirements-voice.txt`), which is good.

## 2. Similar projects from web search

Search: three queries, results read as page excerpts.

| Project | Engine | Vertical 9:16 | Word captions | Agent skills | License (per source) |
|---|---|---|---|---|---|
| [heygen-com/hyperframes](https://github.com/heygen-com/hyperframes) | HTML, GSAP, CLI renderer | ✓ | ✓ | ✓ | Apache 2.0 |
| [remotion-dev](https://www.remotion.dev/docs/agents.md) (official skills) | React, Remotion | ✓ | ✓ | ✓ | MIT (skills); Remotion itself is source-available |
| [kajisho5/ffmpeg-skill](https://github.com/kajisho5/ffmpeg-skill) | ffmpeg, Python | — | ✓ | ✓ | not stated |
| [agricidaniel/claude-shorts](https://skillselion.com/skills/agricidaniel/claude-shorts/shorts) | Remotion | ✓ | ✓ | ✓ | not stated |
| [tenfoldmarc/video-edit-skill](https://github.com/tenfoldmarc/video-edit-skill) | ffmpeg, phone footage | ✓ | — | ✓ | not stated |
| [affaan-m/ecc (video-editing)](https://skillselion.com/skills/affaan-m/ecc/video-editing) | ffmpeg, Remotion, ElevenLabs, fal.ai | — | — | ✓ | MIT (per listing) |
| [SwiftClip](https://github.com/zz41354899/SwiftClip/wiki) | Remotion, 30 templates | ✓ | — | ✓ | not stated |
| [digitalsamba/claude-code-video-toolkit](https://github.com/digitalsamba/claude-code-video-toolkit) | Python, moviepy | ✓ | — | ✓ | MIT (per source) |
| [Ali Abassi remotion-templates](https://skills.sh/ali-abassi) | Remotion | ✓ | — | ✓ | not stated |

Legend: ✓ mentioned in the source, — not mentioned in the source, which does not mean the project lacks it.

## 3. What these projects have in common

1. **A render engine driven by code.** HyperFrames (HTML and GSAP) or Remotion (React). The video is a text file the agent edits.
2. **Agent skills.** Instructions in the `SKILL.md` format for Claude Code or Codex, more and more often for several agents at once.
3. **9:16 templates.** Ready 1080×1920 sizes and layouts with margins for the platform interface.
4. **Word captions** based on a transcript with word times, in most projects focused on reels.
5. **Local sound and transcription tools** (Whisper or faster-whisper), often optional because they are heavy.
6. **The loop: plan, review sheet, render.** Good projects show a preview before the render, and so does szyman-reel-studio.
7. **Downloading other people's material.** Some projects fetch video from platforms, which needs legal attention.

## 4. Conclusions for ZAWStudio Reels Kit

- Keep the **core in plain Python** without heavy dependencies and treat **skills as the main product**.
- Treat a render engine such as HyperFrames or Remotion as an optional dependency.
- Add **simple rule validation** (margins, LUFS, format), because it is easy to test.
- Do not include modules that download other people's material without clear information about rights.
- Show finished sample projects, which are now in `examples/`.

## 5. Cover in the profile grid

Checked on 2026-12-22. No official page with the crop was found, so `reels cover --grid` follows what independent guides agree on.

- Instagram shows 3:4 previews in the profile grid, which keeps the middle 1080 × 1440 px of a 1080 × 1920 cover:
  [Buffer](https://buffer.com/resources/instagram-grid).
- TikTok uses a similar 3:4 crop according to third-party guides only.
- Keep the title of a cover away from the top and bottom 240 px, and check the result in the app before publishing.

## 6. Zones covered by the apps

Instagram, YouTube and TikTok were checked on 2026-12-22, the others on 2026-12-25. Only Pinterest publishes zones for normal posts, the other sources describe **ads**.
Treat the zones as careful estimates and check the finished film in the app.

| Platform | Source says | On 1080 × 1920 |
|---|---|---|
| Instagram | leave 14% at the top, 35% at the bottom and 6% on each side free: [Reels ads guide](https://www.facebook.com/business/ads-guide/update/video/instagram-reels?locale=en_US) | 269 and 672 px |
| YouTube | safe zone picture for vertical ads: [Shorts ads](https://support.google.com/google-ads/answer/13547298?hl=en), [overlay](https://services.google.com/fh/files/misc/youtubesafezoneoverlay_vertical_final.png) | 288 and 672 px |
| TikTok | a template to download, without numbers in the text: [ad specifications](https://ads.tiktok.com/help/article/video-ads-specifications?lang=en) | 240 and 660 px, measured on the template |
| Facebook | leave 14% at the top, 35% at the bottom and 6% on each side free: [Reels ads guide](https://www.facebook.com/business/ads-guide/update/video/facebook-facebook-reels?locale=en_US) | 269 and 672 px, 65 px on each side |
| Pinterest | leave 270 px at the top, 65 px on the left, 195 px on the right and 790 px at the bottom free: [Pin specifications](https://help.pinterest.com/en/article/review-pin-specs) | the same |
| Snapchat | a picture with 10% at the top, 35% at the bottom, 6% on each side and 15% on the right from 45% above the bottom, one area for Stories, Spotlight and ads: [safe zones](https://businesshelp.snapchat.com/s/article/safe-zones?language=en_US) | 192 and 672 px, 65 px on the left and 162 px on the right |
| LinkedIn, X, Threads | no zones on the pages that we could open | not stated |

- An ad with a disclaimer or an extra link needs more space: about 40% at the bottom on Instagram and from 812 to 1015 px on TikTok.
- The side margin of 130 px stays larger than the 6% that Instagram and Facebook ask for. Pinterest and Snapchat need more on the right.
- For 4:5, 1:1 and 16:9 the zones are [calculated from these values](architecture/13-render-settings.md#other-shapes), not taken from a source.

## To verify before a decision

- Current stars, last commit dates and licenses. Listings give different numbers, e.g. about 20 thousand stars for HyperFrames,
  which comes from an aggregator and may be outdated.
- Whether the listed skills work with current versions of Claude Code and Codex.
