---
name: reel-loudness
description: >-
  Measures the loudness, true peak and loudness range of a finished reel with `reels loudness` and compares them with the
  loudness target of the project and the -1.5 dB limit. Use after the sound edit or before delivery, when the user
  mentions loudness, normalization, distortion, peaks, "too quiet" or "too loud".
---

# Loudness

The finished stereo file should have the loudness of its project with a tolerance of ±1 LU, and a true peak of **at most −1.5 dB**.
The target is **−14 LUFS**, unless `target_lufs` in the film file or in `reel.json` says something else. `reels check` prints it with its place.

## Rules

- **Measure the file you deliver.** Mono saved on two channels is about 3 dB louder than the mono source, so measuring the source is not enough.
- **Change the target in one place.** Write `target_lufs` in `data/reel.json` when the user or a client asks for another loudness, and render again.
- **Do not measure a preview.** It may have a different soundtrack.
- **Speeding up a voice:** use the `atempo` filter in ffmpeg. Algorithms such as rubberband can dull the voice.
- **Effects must not cover speech.** Check intelligibility separately when the user asks for it.
- **Music must not cover speech.** For a text film with a voice and music, `reels render` prints how far the voice is above the music. After a `[WARN]`, lower the `volume` of the music or raise `duck_db`.
- **Short clicks stay quiet.** When the message says that loud peaks keep the film quiet, add music or a voice, or choose longer sounds. A higher `volume` does not help.

## Measuring

```sh
reels loudness work/projects/<slug>/out/<slug>.mp4
```

The command needs `ffmpeg` in PATH and prints all values, so do not measure them by hand:

| Line | What to do with it |
|---|---|
| loudness | the average of the whole file; `[FAIL]` and exit code 1 outside the tolerance |
| true peak | `[WARN]` above −1.5 dB: lower the loudest hits, or make the whole sound quieter when the message says so |
| loudness range | the difference between quiet and loud parts; only a hint in a film under 2 minutes, so set no target for it |
| highest short-term loudness | the loudest 3 seconds; far above the average means that one part sticks out |
| loudest and quietest moments | listen to these seconds first; `silence` in the middle of a film can be a missing sound; in a film under 9 seconds there may be no room for a quietest one |

A sound shorter than 3 seconds has only the first two values.

## Report

- The measured loudness and true peak, with the target and the limit.
- The loudest and quietest moments with their times, when one of them sounds wrong.
- Outside the tolerance, say whether the sound should be louder or quieter, and wait for approval before rendering again.
