# Examples

Two finished films to learn from. Run the commands from the main folder of the repository, after the [installation](../README.md#install).

| Example | Engine | What it shows |
|---|---|---|
| [text-film](text-film/) | `ffmpeg` | scenes, fades, colored backgrounds and captions from JSON files, without any code |
| [animated-film](animated-film/) | `motion` | five animated scenes cut to the beat, music written in Python and highlighted captions |

```sh
reels render examples/text-film
reels render examples/animated-film
```

Each film is saved in the `out/` folder of its example, which git ignores.

## Every stage

1. **Brief.** `brief.md` holds the goal and the plan of the scenes.
2. **Check.** `reels check examples/animated-film` finds broken settings and text that the apps would cover.
3. **Captions.** `reels captions examples/animated-film examples/animated-film/captions.srt --replace` imports the text with its timing.
4. **Review.** `reels frames examples/animated-film --zones` saves a sheet of frames with the covered places shaded. `reels frames examples/text-film --zones` does the same for the text film.
5. **Preview.** `reels render examples/animated-film --quality draft --from 4 --to 9` renders only a part.
6. **Render.** `reels render examples/animated-film` makes the film and checks its loudness and file size.
7. **Other shapes.** `reels render examples/text-film --ratio 1:1` makes a square film from the same texts. `4:5` and `16:9` work too.
8. **Cover.** `reels cover examples/animated-film --at 7.9 --grid` saves a sharp picture for the profile.

## Make it yours

Copy a folder to `work/projects/<name>/` and correct the paths in `data/`: `font` and the `file` of the captions in `film.json`, or `page` and `score` in `motion.json`. In the animated film, change the font address in `film/style.css` to `/examples/assets/fonts/ArchivoBlack-Regular.ttf` or to your own font. The copy may read `examples/assets/`, because `allow_folders` in its `motion.json` names that folder.

The scenes of the animated film follow the lengths in `data/timeline.json`. One new length there moves the later scenes and their sounds. Set the new sum in `duration_s` of `data/reel.json` and `duration` of `data/motion.json`, and import captions with new times.

## Licenses

The graphics are drawn by the code and the sound is made by `film/score.py`, so both have the [MIT license](../LICENSE) of this repository. The Archivo Black font has the [SIL Open Font License](assets/fonts/OFL.txt). Every file in `assets/` is listed with its license in [manifest.json](assets/manifest.json).
