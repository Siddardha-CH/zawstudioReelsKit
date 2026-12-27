---
name: reel-sound-design
description: >-
  Composes reel music and sound effects: beat, bass, chords, risers, impacts, whooshes and mastering to -14 LUFS. Use when the
  user says the audio hums, is boring or annoying, wants music without copyright problems, or sound matched to the edit.
---

# Sound design

Goal: music that leads the edit and effects that give the picture weight. A constant tone is not music.

## Steps

1. Take the BPM and grid from `reel-hook-pacing`. Picture and sound share one timetable: when the film has `data/timeline.json`, take the times from `load_sequence()`.
   Sounds of single movements belong in the film page: `cue(parts.price.start, 'whoosh', { strength: 0.7 })`, so they move with their scene.
2. Write `film/score.py` with a `compose()` function that returns 48 kHz stereo. Write `compose(cues)` when the page has cues, and add them with `play(effects, cues)` from `reelskit.sound.effects`.
   A film that needs only effects has no `score.py`: the kit plays the cues itself. Use `reelskit.sound.synth` and `reelskit.sound.mix`.
3. Set the harmony: a key and 4 chords, one per bar. The bass plays the root, chords fill the middle, the melody sits on top.
4. Put the layers on separate `Bus` tracks: drums, bass, music, effects.
5. Arrange them:

   | Part | What plays |
   |---|---|
   | hook | single hits matched to the cards, with silence between them |
   | tension | `riser`, a denser snare, a filter that opens |
   | just before the drop | 0.1 to 0.25 s of silence |
   | drop | full beat, bass, `supersaw`, `crash`, `boom` |
   | middle | one layer enters or leaves every 2 bars |
   | finale | one strong chord with reverb and a clean end |

6. Match effects to movement with the [table of moments](#moment-and-matching-effect). All its names work in `cue()` of the film page too.
   A `whoosh`, a `swipe` and a `rise` are loudest at their cue, and a `riser` ends there.
7. Let the music give way to the kick with `sidechain(...)` on bass and chords.
8. Finish with `mix.master(...)`. For another loudness write `target_lufs` in `data/reel.json`, and the render brings the score there.

## Moment and matching effect

| Moment | Effect | Where it goes |
|---|---|---|
| a scene changes or a large element flies past | `whoosh` | loudest at the cut |
| a card, a photo or a menu slides in | `swipe` | loudest in the middle of the move |
| the seconds before a reveal | `rise` | ends at the reveal |
| the main reveal or a hard cut | `hit` | at the cut |
| the opening shot or a slow, heavy reveal | `boom` | at the first frame |
| a button, a switch or the mouse is pressed | `click` | at the press |
| a countdown, a counter or list items one by one | `tick` | at every step |
| a small element appears, such as a sticker or a badge | `pop` | at its first frame |
| text is typed on the screen | `typing` | with the first letter |
| a photo, a screenshot or a frozen frame | `camera` | at the frame that stops |
| a page, a note or a document turns or unfolds | `paper` | with the move |
| a message or an alert on a phone | `notification` | when it appears |
| a finished step, a check mark, a payment that went through | `success` | when the mark appears |
| a mistake, a wrong answer, a crossed out text | `error` | when it is crossed out |
| an important number, a price or the logo | `bell` | when it stands still |
| a clean, new or shining object | `sparkle` | with the shine |
| a beat of the edit without music | `clap` | on the beat |
| the first shot of a loud part | `crash` | at the cut |
| a fast line, an arrow or a sudden change | `zap` | with the move |
| a distorted picture or a broken text | `glitch` | as long as the distortion |

- `reels sfx play <name> --seed 1 2 3` plays three variants. Ask the owner before you play sound on their computer.
- Text film: `reels sfx add <name> work/projects/<slug>` saves the file and prints the line for `tracks`. Animated film: `effect("click", seed=2)` from `reelskit.sound.recipes` in `score.py`.
- When an effect comes back, take another `--seed` each time.
- Not every movement needs a sound. Start with the main hit and the cuts, and leave the rest silent when the film is clear without it.

## Rules

- Everything below 120 Hz is mono. Only chords, reverb and effects are wide.
- A phone cannot play sub-bass, so the bass needs audible harmonics between 200 and 800 Hz.
- An effect is quieter than the music unless it marks the main hit.
- Use only your own composition or a track with a confirmed license. Do not copy trending melodies.
- A text film (`film.json`) takes a finished track through its `audio` field. `reels check` warns when the track has no license entry.
- A voice and music for a text film stay two files, in the fields `voice` and `music`. The kit lowers the music by `duck_db` (default 12) while the voice speaks. Do not mix them beforehand.
- Several sounds of a text film go into `tracks`, each with a `role` (`voice`, `music` or `effect`) and its start `at` in seconds. Give a scene a `name` and an effect the same `scene`, and the effect moves with the scene. `volume` sets the balance.
- Someone who mixes the sound in another program, or adds music inside an app, needs `reels render <project> --stems`: the voice, the music and the effects as WAV files, and the film without music. In an animated film `compose()` must then return `{"voice": ..., "music": ..., "effect": ...}` instead of one array. Leave out `mix.master` there, because the kit levels the sum.
- For a finished track, `reels beats work/projects/<slug>` finds the tempo and saves the beats to `data/beats.json`. In a text film `--snap` shows how to move the scene changes to them, and `--yes` writes it.

## Checking

- Loudness within ±1 LU of the target that `reels check` prints, −14 LUFS by default, true peak at most −1.5 dB, no clicks at the cuts.
- `reels loudness work/projects/<slug>/out/<slug>.mp4`.
- A measurement does not replace the ear. Ask the owner to listen on a phone and in headphones.
