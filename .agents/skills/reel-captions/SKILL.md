---
name: reel-captions
description: >-
  Prepares word-by-word highlighted captions for a reel from a voice-over or dialogue recording. Use when the user says
  "captions", "subtitles", "TikTok-style captions" or "highlight the words".
---

# Word captions

Text first, timing second. Captions are only as good as the text behind them.

## Steps

1. **Transcribe.** `reels captions work/projects/<slug> --from-audio <file> --language en` finds the words on this computer and saves
   them with their times. `reels doctor` says if the speech model can run. A missing model is a large download, so ask the user
   first, and add `--yes` only after their answer. Treat the result as a draft.
2. **Correct the text** to match what was really said. Remove fillers such as "um", unless they matter for the rhythm.
3. **Pronunciation.** Write numbers, abbreviations and names the way they are spoken, e.g. "240" as "two hundred forty", so that the alignment works.
4. **Align.** Every word gets a start time. Check low-confidence words by hand. After step 1 correct the words in
   `data/captions.json`, in `text` and in `words`, and run `reels captions work/projects/<slug>` until nothing is wrong.
5. **Split into blocks** of 1 to 3 words without breaking a question or a short sentence. A new speaker starts a new block.
   Step 1 does this on its own, but it does not know the speakers.
6. **Import and check.** For text from another program, save the blocks as an SRT, WebVTT or ASS file and run `reels captions work/projects/<slug> <file>`.
   Word times are kept only from WebVTT, written as `First <00:00:01.250>words`. In the other formats use one word per
   caption for exact highlights. Remove lines that automatic captions repeat in the next block. Fix every `[FAIL]` in the
   file that you import. For a `[WARN]` about the reading time, give the caption more time or shorten the text. For
   missing characters, use a font that has them. Import again with `--replace`.
   `reels cut work/projects/<slug> --remove-silence` takes long pauses of a person who speaks out of the cut list. Add B-roll
   to the list after this step, because its silent parts are removed too.
   For a recording that `reels cut` joins from parts, save the file next to it as `talk.srt` for `talk.mp4`: every cut moves its captions.
   When the recording was cut again in another program, move the saved captions instead: `--shift -0.4 --from 12`, `--scale 0.96` or
   `--merge 0.8`. Show the user the table from `--dry-run` first.
7. **Show.** In an animated film use `captions(stage, list, { style: 'pop', accent: '#FF3B30' })` from `motion.js`, described
   in `docs/architecture/02-pipeline.md`. Choose one style for the whole film from the table below. Only for another look leave
   out `style` and write CSS for `.caption`, `.word` and `.word.spoken`. In a text film add `captions` with the path of the file
   to `film.json`. It shows whole captions without a highlight. When `reels check` names a caption that is too wide, put a line
   break in its text.
8. **Style.** Keep captions off faces and inside the free height from `reel-safe-margins`. The apps cover the bottom 35%.
9. **Review sheet.** Show a few frames at key moments. Render the whole film only after approval.

## Styles

| Content | Style |
|---|---|
| calm film, interview, product, long sentences | `minimal` |
| song, rhyme, text to read along | `karaoke` |
| opening, short statements, fast cuts, up to 3 words in a caption | `pop` |
| tutorial, list, busy picture behind the text | `box` |
| command, message, quote, search | `typewriter` |

`karaoke`, `pop` and `box` follow single words, so they need word times or short captions. Take the accent from the brand.

## Report

- Words with low timing confidence.
- Any emoji you added. Use one or two per reel at most, only on key words.
