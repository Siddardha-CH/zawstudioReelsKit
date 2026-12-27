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

6. Match effects to movement: `whoosh` for transitions, `click` for clicks, `bell` for numbers and the logo, `zap` for fast elements.
   These are names for `cue()` too, see `docs/architecture/02-pipeline.md` for all of them. A `whoosh` is loudest at its cue and a `riser` ends there.
7. Let the music give way to the kick with `sidechain(...)` on bass and chords.
8. Finish with `mix.master(...)`. For another loudness write `target_lufs` in `data/reel.json`, and the render brings the score there.

## Rules

- Everything below 120 Hz is mono. Only chords, reverb and effects are wide.
- A phone cannot play sub-bass, so the bass needs audible harmonics between 200 and 800 Hz.
- An effect is quieter than the music unless it marks the main hit.
- Use only your own composition or a track with a confirmed license. Do not copy trending melodies.
- A text film (`film.json`) takes a finished track through its `audio` field. `reels check` warns when the track has no license entry.
- A voice and music for a text film stay two files, in the fields `voice` and `music`. The kit lowers the music by `duck_db` (default 12) while the voice speaks. Do not mix them beforehand.
- Several sounds of a text film go into `tracks`, each with a `role` (`voice`, `music` or `effect`) and its start `at` in seconds. Give a scene a `name` and an effect the same `scene`, and the effect moves with the scene. `volume` sets the balance.
- For a finished track, `reels beats work/projects/<slug>` finds the tempo and saves the beats to `data/beats.json`. In a text film `--snap` shows how to move the scene changes to them, and `--yes` writes it.

## Checking

- Loudness within ±1 LU of the target that `reels check` prints, −14 LUFS by default, true peak at most −1.5 dB, no clicks at the cuts.
- `reels loudness work/projects/<slug>/out/<slug>.mp4`.
- A measurement does not replace the ear. Ask the owner to listen on a phone and in headphones.
