# Roadmap

This is a proposal. The order may change after the first community feedback.

## 0.1.0 (done)

- [x] The `reels` command: `init`, `check`, `loudness`, `version`.
- [x] The 130 px margin rule with tests.
- [x] LUFS measurement with ffmpeg.
- [x] Issue and pull request templates, CI.

## 0.2.0 (done)

- [x] Python 3.14 as the required version.
- [x] Skills in `.agents/skills`.
- [x] Rendering with the `ffmpeg` provider (`reels render`) and a loudness check afterwards.
- [x] CI Runner: `reels ci` and the GitHub Actions workflow.
- [x] Tokens (`REELS_<NAME>_TOKEN`), JSONL events and HMAC webhooks.
- [x] Assets: SHA-256 manifest, licenses, verification.
- [x] Documentation in `docs/architecture/` and the page in `site/`.
- [x] `motion` engine: HTML, SVG and WebGL animation, motion blur, up to 60 fps.
- [x] Music and effect synthesis with mastering (`reelskit.sound`).
- [x] Review sheet of frames (`reels frames`).
- [x] Recommended fps and size from content, footage and platform, with 720p, 1080p and 4K output.
- [x] Six editor skills.
- [x] Private `work/` folder separated from the code.
- [x] Project, documentation and skills in English.
- [x] `src` layout with one subpackage per domain.
- [x] Optional `hyperframes` provider (HTML and GSAP).
- [x] Caption import from SRT with a timing check (`reels captions`).
- [x] Sample projects in `examples/` that go through every stage.

## 0.2.1 (done)

- [x] Corrections in rendering, sound, captions, assets and webhooks.

## 0.3.0 (done)

- [x] Text films with several texts, video clips, a voice with music and captions.
- [x] Video clips, CSS curves, springs, `reveal` and `stagger` in animated films.
- [x] One theme with the colors, fonts and logos of a brand.
- [x] Captions from WebVTT and ASS, with tools to move and join them.
- [x] Checks of margins in animated films, loudness peaks, flashing, loops and black or frozen parts.
- [x] Beats of the music, a picture of the sound, previews as GIF, WebP and APNG.
- [x] Saved versions, a review page for clients, credits and a report of shared files.
- [x] Progress of a render and JSON output of every command.
- [x] A film page reads only its own files and loads nothing from the internet without permission.

## Out of scope for now

- Downloading material from social platforms. It needs a review of rights and terms for each platform.
- Automatic publishing. The project publishes nothing without a human decision.
