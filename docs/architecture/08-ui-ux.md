# 08. Terminal UI and UX

The interface is the terminal, because the agent and the human work in the same place. The helpers are in `src/reelskit/cli/console.py`.

## Rules

1. **Text labels:** `[OK]`, `[FAIL]` and `[WARN]`. No emoji, because a Windows console may not show them.
   A warning asks a person to look at something and does not change the exit code.
2. **One message per line.** The result first, then the detail.
3. **An error says what to do.** A missing token names the variable to set.
4. **Failures and warnings go to standard error**, except for summaries such as `reels ci`.
5. **Machine output only where needed.** `reels events` prints JSON Lines.
6. **Exit codes:** `0` success, `1` a check failed, `2` wrong usage or a missing program, `130` stopped with Ctrl+C.
7. **Plain English** without jargon.

## Tables

`console.table(headers, rows)` aligns columns to the widest cell. It counts the columns of a terminal, because a Chinese or Japanese letter and most emoji take two.
Names of folders can hold anything, so `cli/columns.py` replaces control characters with `?` and cuts the middle out of a name that does not fit: `a-very-long-...k-version-2`.

```text
Skill          Description
-------------  ------------------------------------------
reel-brief     Collects the brief before a reel is written
reel-loudness  Measures the loudness of a finished file
```

## Sample output

```text
[OK] configuration and margins are valid
[FAIL] scene 2: right edge at 980 px, maximum is 950 px
```

## Flashing light

`reels flashing <file or folder>` searches a finished film, or the full render of a project, for flashes that can cause a seizure in people who are sensitive to light.

**This is help for the author of a film. It is not a medical test and not a certified analysis, and a film that passes is not proven to be safe for everyone.** The command says so after every check.

```text
[FAIL] my-film.mp4 from 2.10 to 3.18 s: 7 flashes in one second, the limit is 3
Frames of these moments (4): work/projects/my-film/out/my-film.mp4-flashing
```

The exit code is `1` when the film fails. The saved frames show the light and the dark state in turns, and their names hold the second of the film. The next check of the same film replaces them. The folder has the full name of the film, so `clip.mov` and `clip.mp4` keep their own frames and their own softened copies.
`reels render` does not start this check. It needs ffmpeg and `numpy` from the `motion` extra, and one minute of a 1080 x 1920 film took about 10 seconds on the computer where it was written.

### What counts as a flash

The limits come from [WCAG 2.2, success criterion 2.3.1](https://www.w3.org/TR/WCAG22/#three-flashes-or-below-threshold), and its definitions of [flash thresholds](https://www.w3.org/TR/WCAG22/#dfn-general-flash-and-red-flash-thresholds) and [relative luminance](https://www.w3.org/TR/WCAG22/#dfn-relative-luminance), read on 2026-12-25. The numbers are in `standards.py`.

| Rule | Limit |
|---|---|
| Brightness | relative luminance changes by at least 10% of the maximum and back, and the darker state is below 0.80 |
| Red | a change to or from saturated red (at least 80% of the linear light is red) that moves the color by more than 0.2 in the CIE 1976 UCS diagram, and a change back |
| Number | more than three flashes within any one second; one change is half a flash, so 3.5 is too many |
| Area | flashing places cover more than 25% of any 10 degree field of view |

- **Every place is followed on its own.** The picture is divided into 90 x 160 cells, and each cell is measured from one peak to the next. A flash that takes several frames counts, and a slow fade is only one change.
- **The size on the screen is an assumption.** WCAG estimates a 10 degree field as 341 x 256 px of a 1024 x 768 px screen. The check shows the film 432 x 768 px large there, as tall as that screen and about as wide as a large phone. The limit is then 6.6% of the picture. A film of 360 x 640 px would have a limit of 9.5%, so the larger size is the stricter choice. A film of another shape is measured as if it filled the same space.
- **The film plays in a loop**, as reels do. Flashes at the end and at the start of the film add up.
- **Nearly black has no clear color** and counts as neutral, so noise in the dark is not a red flash. The border is the smallest red change of the older [WCAG 2.0](https://www.w3.org/TR/2008/REC-WCAG20-20081211/#general-thresholddef), 20/320 of the light.

### What it does not see

- Flashes that jump between places are not added up, because each place counts only its own changes.
- Stripes and other regular patterns are not part of this criterion and are not checked.
- A film held close to the eyes or shown on a large screen covers more of the view than assumed.
- An HDR film is refused, because WCAG measures HDR in another way.
- Fast movement over a pattern with strong contrast can be reported too. Look at the saved frames before you change the film.

### Softening

The best repair is in the film: fewer, smaller, slower or weaker flashes. `--soften` offers a quick one. It asks first, or takes `--yes` as the answer, and writes `<file>.softened.mp4`, for example `my-film.mp4.softened.mp4`, next to the film with the [`photosensitivity`](https://ffmpeg.org/ffmpeg-filters.html#photosensitivity) filter of ffmpeg.
The film itself never changes. The copy keeps AAC sound as it is, and any other sound becomes AAC, because MP4 cannot hold every kind and phones do not play every kind. The copy is checked again, and the exit code is `0` only when it passes.
The filter mixes neighbouring frames, so a strobe turns into an almost still gray picture and text in it loses contrast. Watch the whole copy before you publish it.

## Browser

The project page in `site/` is static, without scripts or external fonts. There is no dashboard. Adding one needs a separate decision and a section here.

### Review page

`reels review` saves a page for a person who has no terminal: a client. Its template is in `src/reelskit/delivery/review/`, and
[02-pipeline.md](02-pipeline.md#review-page-for-a-client) describes what it holds.

1. **One file.** Film, style and script are inside. The page loads and sends nothing, and its Content Security Policy refuses requests, forms and any other script.
2. **The film comes first.** The scenes stand next to it and the field for a note is always close. On a phone everything stands in one column.
3. **A note belongs to a moment.** A click on a scene moves the film and the note. A note that you have started keeps its time while the film plays on.
4. **Nothing is lost quietly.** The page asks before it deletes a note and before it closes with unsaved notes.
5. **Everyone can use it.** Every action works with the keyboard and has a visible focus and a label. Colors follow the light or dark setting of the system,
   and no message depends on color alone.
