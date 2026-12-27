# 08. Terminal UI and UX

The interface is the terminal, because the agent and the human work in the same place. The helpers are in `src/reelskit/cli/console.py`.

## Rules

1. **Text labels:** `[OK]`, `[FAIL]` and `[WARN]`. No emoji, because a Windows console may not show them.
   A warning asks a person to look at something and does not change the exit code.
2. **One message per line.** The result first, then the detail.
3. **An error says what to do.** A missing token names the variable to set.
4. **Failures and warnings go to standard error**, except for summaries such as `reels ci`.
5. **Text by default, JSON on request.** Every command accepts `--json` and then prints one [JSON object](#json-output) with stable message codes.
   Without the option only `reels events` prints for programs, one JSON object per line.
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
[OK] loudness target -14 LUFS (default)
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

## JSON output

`--json` works with every command, before or after its name. The command then prints one JSON object instead of text:

```sh
reels check work/projects/my-film --json
```

```json
{
  "ok": false,
  "messages": [
    {
      "level": "fail",
      "code": "margin.right",
      "text": "title: right edge at 980 px, maximum is 950 px"
    }
  ],
  "files": [],
  "data": {
    "project": "work/projects/my-film",
    "problems": 1,
    "warnings": 0,
    "film_file": "work/projects/my-film/data/motion.json",
    "reel": {
      "content": "auto",
      "platform": "all",
      "fps": "auto",
      "resolution": "auto",
      "quality": "standard",
      "duration_s": 4
    },
    "safe_area": {
      "left": 130,
      "right": 950,
      "top": 288,
      "bottom": 1248
    },
    "ratios": {
      "9:16": {
        "left": 130,
        "right": 950,
        "top": 288,
        "bottom": 1248
      }
    },
    "target_lufs": null,
    "target_source": null,
    "tolerance_lu": null,
    "platforms": [
      "instagram",
      "tiktok",
      "youtube"
    ]
  }
}
```

| Key | Contents |
|---|---|
| `ok` | `true` when the exit code is `0` |
| `messages` | everything that the command says, in order: a `level` (`ok`, `warn`, `fail`, `note`), a `code` and the `text` |
| `files` | paths that the command wrote |
| `data` | values of the command, see the table below; `_s`, `_mb` and `_lufs` at the end of a name are units, and `null` means that there is no value |

- Compare the `code`, never the `text`. A text can be improved in any release, a code stays the same. It also does not depend on a
  caption, a name or an error of another program inside the text.
- The exit codes are the same as without the option. The object is also printed for a wrong argument, an error and Ctrl+C.
- The object comes at the end of the command. `reels webhook serve --json` prints it when the receiver stops, and
  `reels watch --json` after Ctrl+C, with the messages of every check until then.
- Standard output holds nothing but the object, and failures and warnings are in it too. What other programs print, for example a tool
  that `score.py` starts, goes to standard error, together with the traceback of an unexpected error.
- Characters outside ASCII are escaped (`\u017c`), so the object is read correctly in every terminal. Windows paths keep their backslashes.

| Command | `data` |
|---|---|
| `check` | `project`, number of `problems` and `warnings`, `film_file`, `reel` with the values from `reel.json`, `safe_area` with the edges in layout pixels, `ratios` with these edges for every checked shape, `platforms` that the check stands for, and the loudness as `target_lufs`, `target_source` and `tolerance_lu`, null when there are problems or no sound is planned |
| `check --deep` | also `texts_outside` with `ratio`, `text`, `side`, `outside_px` and `at_s`, or null when the page was not measured |
| `check --beats` | also `beat_distances` with `second`, `change` and `late_s`, which is below 0 for a change before its beat |
| `schema` | `schemas` with `file` and `schema_file`; with the name of a file its `schema`; with `--out` only the saved `files` |
| `list` | `projects` with the facts of every project, full names and times, and a `status`: `damaged`, `failed`, `outdated`, `unchecked` or `passed` |
| `clean` | `leftovers` with the `path`, `bytes`, `changed_at` and `state` of every temporary folder: `stopped`, `in use`, `other computer` or `no marker`; `projects` with `sources_bytes`, `results_bytes` and `previews`, the size of the `assets`, and `deleted` with `deleted_bytes` |
| `config` | `settings` with the `value` and the `source` of every setting, and `config_files` with the files that were read |
| `recommend` | `recommended` with `fps`, `size`, `width`, `height` and a reason for both, `settings` with what a render would use, and `platforms` that the notes are about |
| `render` | `project`, `film_file`, `settings`, `engine`, `preview` with `from_s` and `to_s`; for a whole film also `file_size_mb`, `max_file_size_mb`, `loudness_lufs`, `target_lufs`, `target_source`, `tolerance_lu`, `true_peak_db` and `unexpected_parts` with `kind`, `start` and `end`. With stabilized clips also `stabilized` with `clip`, `zoom` and `strength`, both from 0 to 1. A text film also gives `voice_over_music_db`, null when it has no voice or no music. With `"loop": true` also `loop`, as below. The files of `--stems` are in `files` |
| `export` | `project`, `film_file`, `settings` for every platform, and `exports`, one object for every platform with `platform`, `ready`, `result`, `made`, which is `rendered`, `copied` or `encoded again`, `folder`, `film`, `cover`, `captions`, `post_text`, `width`, `height`, `length_s`, `file_size_mb`, `loudness_lufs`, `warnings`, and `details` with the values of its render; a file that was not saved is null |
| `render`, `check`, `frames`, `watch`, `cover`, `preview-image` | also `params` with every value of a film that has parameters |
| `batch` | `films`, one object for every row with `row`, `film`, `params`, `length_s`, `ready`, `result` and `details` with the `data` of its render |
| `versions` | `versions`, or one `version` with `--version`: `number`, `film`, `rendered_at`, `kit_version`, `note`, `settings`, `measured`, `commit`, `uncommitted_changes`, `sources` and `differences`; `--remove` and `--keep-last` give `to_remove` |
| `preview-image` | `part` with `from_s` and `to_s`, `draft_reason`, `reductions`, `file_size_mb`, `max_file_size_mb`, `width`, `height`, `fps`, `detail` |
| `review` | `film`, `file_size_mb`, `width`, `height` |
| `notes` | `notes_file`, `about`, `kind`, and `notes` with `second`, `text`, `scene` and `scene_text` |
| `flashing` | `film`, `limit_per_s`, and `moments` with `start_s`, `end_s`, `flashes`, `red` and `loops`; `--soften` also gives `softened` with the `film` and `moments` of the copy |
| `loop` | `loop` with `film`, `smooth`, and the results for `picture` and `sound` |
| `loudness` | `file`, `loudness_lufs`, `target_lufs`, `target_source`, `tolerance_lu`, `true_peak_db`, `loudness_range_lu`, and `moments` with `start` and `lufs` |
| `wave` | `sound_source`, `scene_changes`, `change_source`, and `places` with `start`, `end`, `label` and `reason` |
| `sfx list` | `effects` with `name` and `moment` |
| `sfx add` | `effects` with `name`, `seed`, `file`, `length_s` and `loudest_s`, the time of its loudest part after its start |
| `beats` | `music` with `file`, `from_s`, `to_s` and `at_s`, `tempo_bpm`, `confidence`, `beats`, `bars`; `--snap` gives `plan` with `second`, `new_second`, `change`, `frames` and `obstacle`, and the others only when it finds the beats itself |
| `credits` | `post` with the text for the post, and `credits` with `file`, `license`, `title`, `kind`, `author` and `source` |
| `theme import` | `tokens` with `name`, `type`, `variable`, `value` and `file` |
| `assets report` | `equal` and `similar` with groups of files, `maybe_used`, `unused`; a file has `file`, `bytes`, `used_by` and `maybe_used_by` |
| `captions` with `--shift`, `--scale` or `--merge` | `changes` with `caption`, `old_time`, `new_time` and `text` |
| `doctor`, `ci` | `checks` with `name`, `ok` and `message`; `doctor` also `ready_engines` |
| `events` | `events`, the same objects that the command prints as JSON Lines without the option |
| `completion` | `script` with the text to save |
| `profiles`, `skills list` | their tables as objects |
| `captions`, `assets`, `frames`, `watch`, `cover`, `version` | the number of `captions` or `entries`, `times_s`, `at_s` with `settings`, and `version` |

A new command needs no code for this, because every message that it prints with `console.py` or `print` is collected. It can add more:

- `console.show(table, name=values)` prints a table, and with `--json` it gives the values instead. `console.provide(name=value)` only gives the values.
- `console.wrote(path)` adds a file. The messages `[OK] rendered: <path>` and `[OK] saved ...: <path>` do it by themselves.
- `console.row(ok, name, message)` prints the result of a check. A failure can have many lines and stays one message.
- An error with several problems is a `SpecError` with a list of them. Each problem becomes a message.
- A new message gets its code in `src/reelskit/cli/codes.py` and a row in the list below. A test keeps the two equal.
- The pattern of a message that holds a text of the user starts with `^` and ends with `$`: `^caption \d+: no time: '.*'$`. When a name
  comes first, the pattern ends with the fixed words and `$`: `: duplicate id$`. Then no caption or name can give another code. Add
  such a message to `UserTextTests` in `tests/test_codes.py`.

### Message codes

| Code | Example |
|---|---|
| `command.stopped` | `stopped by the user` |
| `command.crashed` | `unexpected error: ZeroDivisionError: division by zero` |
| `command.help` | `usage: reels check [-h] [--json] project_dir` |
| `argument.missing` | `the following arguments are required: project_dir` |
| `argument.unknown` | `unrecognized arguments: --fast` |
| `argument.invalid` | `argument --size: invalid choice: '8k' (choose from 720p, 1080p, 4k)` |
| `argument.no_effect` | `--workers works only with motion.json, and data/film.json is rendered by its film provider` |
| `argument.no_answer` | `nothing was removed, because nobody answered the question. Add --yes to skip it` |
| `program.missing` | `ffmpeg was not found in PATH. Install it and try again.` |
| `program.failed` | `ffmpeg failed: Error opening output file` |
| `cue.unknown` | `no effect has the name 'woosh', so its cue at 1.2 s is not heard, did you mean 'whoosh'?` |
| `cue.outside` | `the cue 'bell' at 9 s comes after the end of the film (8 s)` |
| `cue.unused` | `the sounds of cue() in the film page are not heard, write compose(cues) in film/score.py to get them` |
| `cue.not_read` | `the cues of the film page were not read, so the picture is without them: the film page did not start: scene is not defined` |
| `page.blocked` | `the film page did not start: blocked https://example.com/a.css (save it next to the film page). Or allow it in motion.json with "allow_network": ["https://example.com"]` |
| `page.not_ready` | `the film page did not start: window.film.ready did not finish within 30 s. No request is open, so check the promises in ready` |
| `page.not_started` | `the film page did not start: window.film is missing` |
| `page.not_loaded` | `cannot load work/projects/my-film/film/index.html (status 404)` |
| `page.failed` | `the film page failed at 1.5 s: ReferenceError: title is not defined` |
| `page.slow` | `the film page needs more than 30 s to draw 1.5 s of the film, look for an endless loop in its code` |
| `page.not_captured` | `the browser cannot capture 1.5 s of the film: Target closed` |
| `page.not_allowed` | `motion.json: allow_folders cannot open ../other: there is no such folder where reels runs` |
| `page.network_address` | `motion.json: allow_network item 1 must be only a scheme and a host, such as https://example.com, not https://example.com/page` |
| `page.animations` | `these animations of the page follow the film time from the start of their scene: drop, spin.` |
| `page.transitions` | `a CSS transition does not play in a film, only its end is shown: opacity. Use tween() or @keyframes instead` |
| `page.allowed` | `motion.json allows the film page to use https://example.com` |
| `score.failed` | `score.py, line 12: NameError: name 'note' is not defined` |
| `score.no_compose` | `score.py has no compose() function` |
| `score.no_sound` | `compose() in score.py returns nothing, end it with return and the sound` |
| `score.type` | `motion.json: score must be a Python file with a compose() function, not film/song.wav` |
| `name.unknown` | `reel.json: unknown platform 'vimeo'. Available: all, instagram, tiktok, youtube, facebook, linkedin, x, threads, pinterest, snapchat` |
| `file.missing` | `missing file: work/projects/my-film/data/reel.json` |
| `file.unreadable` | `cannot read film.mp4: it is damaged, not fully copied or not a video` |
| `file.system_error` | `[Errno 13] Permission denied: 'out/cover.png'` |
| `file.removed` | `removed: brand/old-logo.png` |
| `json.encoding` | `film.json: is not saved as UTF-8, save it again with the UTF-8 encoding` |
| `json.syntax` | `reel.json: invalid JSON: Expecting ',' delimiter: line 4 column 3 (char 58)` |
| `json.unknown_field` | `reel.json: unknown field qualty, did you mean quality?` |
| `json.missing_field` | `reel.json: missing fields: elements` |
| `json.wrong_type` | `film.json: fps must be a whole number` |
| `json.not_object` | `reel.json: must hold a JSON object` |
| `json.wrong_value` | `reel.json: allowed_parts item 1: kind must be one of: black, frozen, silent` |
| `config.syntax` | `reels.toml: invalid TOML: Invalid value (at line 1, column 11). Write a text in quotes, and a Windows folder with / or in single quotes` |
| `config.unknown_name` | `reels.toml: unknown name platfrom, did you mean platform?` |
| `config.secret` | `~/reels.toml: a secret does not belong here, move webhook_token to an environment variable, such as REELS_SERVICE_TOKEN` |
| `config.wrong_value` | `reels.toml: workers must be a whole number, 1 or more` |
| `config.output_folder` | `reels.toml: output puts the results of work/projects/my-film between its own files, choose another folder` |
| `config.output_taken` | `the results folder D:/films/offer belongs to D:/shop/work/projects/offer, not to D:/school/work/projects/offer: rename one of the two project folders, or choose another output in reels.toml` |
| `param.value` | `--set price: must be from 0 to 9999, not -5` |
| `param.definition` | `film.json: params: price: default must be a number such as 49 or 49.99, not 'cheap'` |
| `param.unknown` | `--set prise: there is no parameter 'prise', did you mean price?` |
| `param.repeated` | `--set price: given more than once, keep one` |
| `table.format` | `offers.csv: is not saved as UTF-8, save it again as CSV with the UTF-8 encoding` |
| `table.columns` | `offers.csv, row 1, column price: is there more than once` |
| `table.cells` | `offers.csv, row 19: needs 3 cells like row 1, not 2` |
| `table.film_name` | `offers.csv, row 19, column file: names the same film as row 4` |
| `table.film` | `offers.csv, row 19: film.json: scenes item 1: text cannot be empty` |
| `project.created` | `project created: work/projects/my-film` |
| `project.next_steps` | `` It already has a short sample film. Next steps:\n1. run `reels render work/projects/my-film` `` |
| `project.exists` | `project already exists: work/projects/my-film` |
| `project.missing` | `no such project: work/projects/my-film` |
| `project.slug` | `` a slug may contain only lowercase letters, digits and hyphens, e.g. `summer-in-gdansk` `` |
| `project.valid` | `configuration and margins are valid` |
| `project.damaged` | `the project my-film is damaged: missing file: data/reel.json` |
| `project.check_failed` | `` my-film: 2 problems in the last check, run `reels check work/projects/my-film` `` |
| `project.render_failed` | `my-film: the last render failed: engine error` |
| `project.none` | `` No projects in work/projects. Create one with `reels init my-first-film`, or open a terminal in the folder that holds work/. `` |
| `project.not_checked` | `` 1 of them have no valid check, run `reels list` to see them. `` |
| `project.not_recorded` | `` the result is not saved for `reels list`: cannot write work/analytics/events.jsonl: Permission denied `` |
| `examples.missing` | `no examples/ here: they are in the main folder of a clone of the repository` |
| `clean.not_deleted` | `` Nothing is deleted yet. To delete what stopped commands left (2 folders, 260.4 MB): `reels clean --yes` `` |
| `clean.nothing` | `There is nothing to delete.` |
| `clean.deleted` | `deleted 2 folders, 260.4 MB` |
| `clean.failed` | `cannot delete work/projects/my-film/out/.reels-1a2b3c4d: Permission denied` |
| `clean.folder_missing` | `no such folder: Videos` |
| `setting.format` | `reel.json: format must be one of: 9:16, 4:5, 1:1, 16:9` |
| `setting.fps` | `reel.json: fps must be one of: auto, 24, 25, 30, 50, 60` |
| `setting.duration` | `reel.json: duration_s must be a number from 3 to 180` |
| `setting.layout_size` | `motion.json: width and height must be 1080 x 1920, choose the output with --size and the shape with --ratio` |
| `setting.loudness` | `reel.json: target_lufs must be from -70 to -5, not 0` |
| `setting.no_effect` | `reel.json: loudness_lufs has no effect, write "target_lufs": -16 instead of it` |
| `setting.motion_blur` | `motion.json: samples must be 1 or more` |
| `margin.left` | `title: left edge at 100 px, minimum is 130 px` |
| `margin.right` | `title: right edge at 980 px, maximum is 950 px` |
| `margin.top` | `title: top edge at 100 px, the apps cover everything above 288 px` |
| `margin.bottom` | `title: bottom edge at 1800 px, the apps cover everything below 1248 px` |
| `element.size` | `title: y and height must be set together` |
| `film.missing` | `no motion.json or film.json in work/projects/my-film/data` |
| `film.not_rendered` | `` there is no work/projects/my-film/out/my-film.mp4, run `reels render work/projects/my-film` first or name another film `` |
| `film.two_files` | `motion.json is rendered and film.json is not: delete data/motion.json to render film.json` |
| `film.length_differs` | `different film lengths: 4 s in reel.json (duration_s), 6 s in motion.json (duration). The render uses motion.json, set the same length everywhere` |
| `film.no_length` | `no length of the film in work/projects/my-film/data, find the reason: reels check work/projects/my-film` |
| `film.not_checked` | `cannot check out/my-film.mp4: WCAG measures HDR in another way, so convert the film to SDR first` |
| `film.no_scenes` | `film.json: scenes is empty, add at least one scene` |
| `film.color` | `film.json: invalid background color: #10101` |
| `composition.missing` | `film.json: missing composition: film/index.html (give the path to its HTML file)` |
| `composition.provider` | `film.json: composition needs the provider 'hyperframes', not 'ffmpeg'` |
| `composition.unused_fields` | `film.json: scenes, font: not used with a composition, put them in its HTML file` |
| `composition.length` | `the composition ends at 5 s, but duration_s in film.json is 6` |
| `composition.no_picture` | `the composition has no picture at 5.5 s` |
| `composition.shape` | `film.json: the composition is a 9:16 page and cannot change its shape: "format" in reel.json has to be "9:16" too, and 1:1 needs a film of its own with an HTML file, size [1080, 1080] and "format": "1:1"` |
| `scene.time` | `film.json: scenes item 1: scene 'Hello': start must be lower than end` |
| `scene.after_film` | `film.json: scene 2 ends after the film (9 s > 4 s)` |
| `scene.name` | `film.json: scenes 1 and 3 have the same name 'menu', give each scene its own` |
| `scene.empty` | `film.json: scenes item 2: text cannot be empty` |
| `scene.text_time` | `film.json: scenes item 1: text 2: start is 9, it must be from 0 s and before 4 s, the time of the scene` |
| `scene.unused_fields` | `film.json: scenes item 1: color, size: not used with texts, each of the texts has its own` |
| `scene.place_and_y` | `film.json: scenes item 1: place and y both set the height of the text, use only one of them` |
| `scene.line_height` | `film.json: scenes item 1: line_height is 9, it must be from 0.8 to 3` |
| `scene.text_size` | `film.json: scene 1: size is 9, it must be from 16 to 1464 px` |
| `scene.text_height` | `film.json: scene 1: the text is 2100 px high, more than the frame, use fewer lines or a smaller size` |
| `scene.parts_height` | `film.json: scene 2: its texts and boxes are 900 px high together, but the apps leave only 820 px uncovered, set their positions for 16:9 in ratios` |
| `scene.text_position` | `film.json: scene 1: y is 1900, it must be from 0 to 1812 px to keep the whole text in the frame` |
| `scene.fade` | `film.json: scene 1: fade_s is 5, it must be from 0 to 2 s, the time of the text` |
| `scene.box` | `film.json: a box in scene 1 leaves the frame` |
| `scene.overlap` | `film.json: scene 1 and scene 2: the texts overlap from 1 to 2 s, change y, place or align of one of them, or its time` |
| `font.missing` | `film.json: missing font file: work/assets/fonts/Main.ttf (put it in work/assets/fonts)` |
| `font.characters` | `film.json: scene 1: characters missing in Main.ttf, use another font or change the text: ż (U+017C)` |
| `font.not_checked` | `film.json: Main.otf has its table of characters in an unknown format, so its characters were not checked` |
| `logo.missing` | `film.json: missing logo file: work/assets/brand/logo.png (put it in work/assets/brand)` |
| `logo.size` | `film.json: scene 1: logo w is 0, it must be at least 1 px` |
| `logo.outside` | `film.json: the logo in scene 1 leaves the frame: 400 px wide at x 900 and y 300, the frame is 1080 x 1920 px` |
| `logo.unreadable` | `cannot read the logo logo.svg, save it as PNG` |
| `audio.missing` | `film.json: missing audio file: work/assets/music/song.wav (put it in work/assets/music)` |
| `audio.license` | `` film.json: work/assets/music/song.wav has no license in an asset manifest, run `reels assets scan` and fill in its license `` |
| `audio.volume` | `film.json: audio: volume must be above 0 and at most 1` |
| `audio.time` | `audio starts at 40 s, but song.wav lasts 30.0 s` |
| `audio.fades` | `film.json: audio: the fades are longer than the film` |
| `audio.role` | `film.json: tracks item 2: role must be voice, music or effect, not 'sfx'` |
| `audio.scene` | `film.json: track 2: no scene has the name 'mneu', did you mean 'menu'?` |
| `audio.start` | `film.json: track 2: starts at 9 s, but the film ends at 8 s, choose a lower at` |
| `audio.cut` | `film.json: track 2: the film ends 0.40 s before the end of work/assets/music/whoosh.wav, start it earlier, or add fade_out_s` |
| `audio.not_checked` | `film.json: ffprobe not found in PATH, so the length of the files in tracks was not checked` |
| `audio.together` | `film.json: audio cannot be used together with voice or music: use voice and music for a voice with music, or only audio for one sound file` |
| `audio.ducking` | `film.json: duck_db must be from 0 to 30, not 50` |
| `audio.voice_level` | `voice is 12 dB above the music` |
| `audio.unreadable` | `cannot read any sound from song.wav` |
| `audio.silent` | `the chosen part of song.wav is silent` |
| `stems.no_sound` | `the film has no sound of its own, so there are no stems to save. Render it without --stems` |
| `stems.one_sound` | `compose() returns one finished sound, so there are no stems to save. Return a dictionary with a sound for each role: {"voice": ..., "music": ..., "effect": ...}` |
| `stems.composition` | `--stems does not work with a composition, because HyperFrames gives one finished sound` |
| `stems.old_file` | `out/my-film.music.wav is from an earlier render, so it does not belong to the new film. Delete it` |
| `footage.skipped` | `footage/clip.mov is left out of the recommendation: the file is empty` |
| `footage.unusable` | `no clip can be used, so the recommendation is the same as without footage` |
| `footage.not_analysed` | `ffprobe not found in PATH, so the footage cannot be analysed` |
| `footage.few_frames` | `clip.mov: saved as 60 fps, but shows about 30 new frames/s` |
| `footage.changing_rate` | `clip.mov: its frame rate changes around 30 fps, so the render converts it to the fps of the film and keeps the sound in place` |
| `footage.hdr` | `clip.mov is HDR, it will be converted to the normal colors of the film` |
| `footage.soft_crop` | `clip.mov: a full-screen vertical crop is enlarged 1.8 times and looks soft` |
| `footage.no_recording` | `no recording to show in work/projects/my-film/video, copy your videos to this folder` |
| `footage.not_shown` | `video/clip.mov is left out of the contact sheet (cannot read clip.mov, it is damaged, not fully copied or not a video)` |
| `footage.not_graded` | `no grade for scene 4, 7, ffmpeg cannot read the pictures` |
| `footage.threshold` | `--threshold must be above 0 and at most 100, not 250` |
| `footage.scenes_saved` | `14 scenes saved: work/projects/my-film/out/footage/scenes.json` |
| `footage.sheet_saved` | `contact sheet saved: work/projects/my-film/out/footage/sheet-01.png` |
| `footage.grades` | `The grades rate the picture and the sound, not the content. Look at the contact sheet before you choose.` |
| `footage.next_step` | `` Copy the scenes that you want to data/cuts.json, `reels cut` joins them to one clip. `` |
| `clip.missing` | `film.json: scene 1: missing clip file: work/assets/video/shop.mp4 (put it in work/assets/video)` |
| `clip.too_short` | `film.json: scene 1: the clip shop.mp4 is shorter than its scene: 2.00 s are left after from_s 0, the scene lasts 4 s. Shorten the scene, lower from_s or use a longer clip` |
| `clip.no_sound` | `film.json: scene 1: the clip shop.mp4 has no sound, set its volume to 0` |
| `clip.hdr` | `clip("shop.mp4") has HDR or wide colors, and this ffmpeg has no zscale to convert them. Install a full build of ffmpeg or save the clip with BT.709 colors` |
| `clip.colors` | `clip("shop.mp4") has colors that ffmpeg cannot convert. Save the clip with BT.709 colors` |
| `clip.unreadable` | `film.json: scene 1: cannot read shop.mp4, it is damaged, not fully copied or not a video` |
| `clip.no_picture` | `film.json: scene 1: song.mp4 has no picture, it is not a video` |
| `clip.not_cut` | `cannot cut shop.mp4 into pictures: ffmpeg failed: Error opening input` |
| `clip.no_stabilizer` | `film.json: scene 1: the clip shop.mp4 cannot be stabilized, because this ffmpeg has no vidstabdetect and vidstabtransform. Install a full build of ffmpeg or set stabilize to false` |
| `clip.not_stabilized` | `cannot stabilize clip("shop.mp4"): ffmpeg failed: Error opening input` |
| `clip.weaker_stabilizer` | `shop.mp4: stabilized, zoom 24%, strength 0.51 instead of 1.00, because more would cut off too much. Look at the clip in the film, a calmer recording gives a steadier picture` |
| `clip.stabilized` | `shop.mp4: stabilized, zoom 8%` |
| `clip.not_loaded` | `cannot load work/projects/my-film/film/.shop.mp4 of clip(".shop.mp4"): names that start with a dot stay private` |
| `clip.no_space` | `the pictures of the video clips can take 2.5 GB, but only 1.0 GB are free. Free some space or render a shorter part` |
| `clip.not_checked` | `film.json: ffprobe not found in PATH, so the length, sound and colors of the clips were not checked` |
| `clip.setting` | `film.json: scenes item 1: clip: volume must be from 0 (no sound) to 1 (full)` |
| `clip.place` | `film.json: scene 1: the y of the clip is 1800, it must be from 0 to 1720 px` |
| `clip.fill_image` | `cannot read the fill image wall.jpg, save it as PNG` |
| `recommend.reason` | `30 fps: it is the safe choice for most reels.\n1080p: it is sharp on a phone and every platform accepts it.` |
| `recommend.choose` | `To choose yourself: reels render <project> --fps 60 --size 1080p --quality standard` |
| `platform.width` | `4k is 2160 px wide, the limit for instagram is 1920 px.` |
| `platform.bitrate` | `4k peaks at 68 Mbps, the limit for instagram is 25 Mbps.` |
| `platform.length` | `the film is 120 s long, the limit for facebook is 90 s for uploads through its API` |
| `platform.ratio` | `the film is 16:9, pinterest asks for 9:16, 4:5 or 1:1` |
| `platform.shared` | `the platform all stands for instagram, tiktok and youtube, choose another platform for its own limits.` |
| `platform.no_zones` | `linkedin publishes no covered zones, so the kit uses the ones of the platform all.` |
| `platform.outdated` | `` the limits of the platform facebook were read on 2026-12-25, more than six months ago, and can be out of date: update reelskit or compare them with the sources in `reels profiles` `` |
| `output.folder` | `cannot save to out, it is a folder: give --out a file name that ends with .mp4` |
| `output.file_type` | `--out must end with .mp4, not 'film.mov'` |
| `output.locked` | `cannot replace out/my-film.mp4: close the program that has it open, remove its write protection or choose another --out` |
| `output.full_render` | `a preview cannot replace the full render out/my-film.mp4, choose another --out` |
| `output.used_by_film` | `the film uses work/assets/video/shop.mp4, and the render would replace it. Choose another --out` |
| `moment.outside` | `99 s is outside the film, choose a moment from 0 to less than 4 s` |
| `moment.short` | `1 to 1.01 s is shorter than one frame` |
| `render.preview` | `file size, picture and loudness are checked only for the whole film.` |
| `render.done` | `rendered: work/projects/my-film/out/my-film.mp4` |
| `render.file_size` | `file size 4.2 MB (all: limit 300 MB)` |
| `export.folder` | `the export needs the folder work/projects/my-film/out/tiktok, but a file has this name. Rename the file` |
| `export.cover_moment` | `the cover shows the film at 2.0 s, choose another moment with --cover-at SECOND.` |
| `export.cover_outdated` | `the cover work/projects/my-film/out/cover.png is older than work/projects/my-film/data/film.json: look at it, or choose a moment with --cover-at SECOND` |
| `export.no_captions` | `the project has no captions, so there is no captions.srt.` |
| `export.no_post_text` | `no post text for instagram and tiktok: write it to work/projects/my-film/publish.md.` |
| `export.films` | `some texts stand in another place for some of the platforms, so 2 films are rendered.` |
| `export.film` | `Film 1 of 2: for instagram and x` |
| `export.copied` | `copied the film of instagram for tiktok, without a new render: work/projects/my-film/out/tiktok/my-film.mp4` |
| `export.encoded` | `encoded the film of instagram again for x, 720p (720 x 1280): work/projects/my-film/out/x/my-film.mp4` |
| `export.leftover` | `an earlier export saved work/projects/my-film/out/x/captions.srt, and the project has no such text any more. Delete it` |
| `export.files` | `files for tiktok: film, cover, captions and post text in work/projects/my-film/out/tiktok` |
| `export.not_ready` | `2 of 3 platforms are ready in work/projects/my-film/out, look at tiktok` |
| `export.ready` | `3 of 3 platforms are ready in work/projects/my-film/out` |
| `batch.films` | `offers.csv: 18 of 20 films are finished and did not change` |
| `batch.film` | `Film 1 of 2: row 19, winter-jacket.mp4` |
| `batch.nothing_rendered` | `Nothing was rendered.` |
| `batch.not_ready` | `18 of 20 films are ready in work/projects/my-film/out/offers, look at row 4, 19` |
| `batch.ready` | `20 of 20 films are ready in work/projects/my-film/out/offers` |
| `batch.not_saved` | `the results were not saved: cannot replace out/offers/results.csv: close the program that has it open` |
| `batch.other_table` | `this folder belongs to another table: out/offers holds the films of /films/jan/offers.csv, not of /films/feb/offers.csv. Rename one of the two tables` |
| `batch.folder` | `the films need a folder with the name of the table: Windows keeps the name nul for a device. Rename nul.csv` |
| `picture.none` | `no unexpected black, frozen or silent parts` |
| `picture.part` | `frozen picture from 1.0 s to 3.5 s` |
| `picture.look` | `look at each of these parts in the film. To keep one, allow it in data/reel.json: {"allowed_parts": [{"kind": "frozen", "start": 1.0, "end": 3.5}]}` |
| `picture.not_checked` | `the film was not checked for black, frozen and silent parts: ffmpeg was not found in PATH. Install it and try again.` |
| `frames.incomplete` | `hyperframes drew 2 of 3 frames` |
| `watch.waiting` | `Watching work/projects/my-film, Ctrl+C ends it.` |
| `file.saved` | `saved the cover, 1080p (1080 x 1920): out/cover.png` |
| `loudness.target` | `loudness target -16 LUFS (from reel.json)` |
| `loudness.measured` | `loudness -14.1 LUFS, target -14 LUFS (default)` |
| `loudness.peak` | `true peak -1.5 dB (limit -1): the highest point of the sound wave, also between two samples` |
| `loudness.peak_high` | `true peak -0.2 dB is above the limit of -1 dB, so the sound can distort when an app compresses it again: lower its loudest moments, or make the whole sound at least 0.8 dB quieter` |
| `loudness.limited` | `the peaks are already at -2.5 dB, so the film cannot be louder: add music or a voice, or, when other sounds play too, lower the volume of the sharpest ones, such as clicks` |
| `loudness.too_short` | `the sound track is shorter than 0.4 seconds, too short to measure: my-film.mp4` |
| `loudness.silent` | `the sound track is silent: my-film.mp4` |
| `loudness.no_sound` | `the file has no sound track: my-film.mp4` |
| `loudness.no_result` | `ffmpeg printed no loudnorm result` |
| `captions.imported` | `12 captions imported to work/projects/my-film/data/captions.json` |
| `captions.exported` | `12 captions exported to work/projects/my-film/out/my-film.pl.srt` |
| `captions.no_word_times` | `SRT cannot hold word times. Use --export vtt to keep them.` |
| `captions.valid` | `12 captions have correct times` |
| `captions.encoding` | `film.srt was read as Windows-1250. Check the special characters.` |
| `captions.not_imported` | `no work/projects/my-film/data/captions.json, import an SRT, WebVTT or ASS file first: reels captions work/projects/my-film <file>` |
| `captions.missing` | `` film.json: missing captions file: data/texts.json (give the path to a captions.json, `reels captions` makes it from an SRT, WebVTT or ASS file) `` |
| `captions.other_saved` | `work/projects/my-film/data/captions.json holds other captions, add --replace to overwrite them` |
| `captions.no_captions` | `the file has no captions` |
| `captions.format` | `line 1: a WebVTT file must start with WEBVTT: 'Hello'` |
| `captions.no_time` | `caption 2, after 0:02.000: cannot read the time: '00:00:02 -> 00:00:04'` |
| `captions.no_empty_line` | `caption 2 (0:02.000 to 0:04.000): an empty line is missing before the next caption` |
| `captions.no_text` | `caption 2 (0:02.000 to 0:04.000): has no text` |
| `captions.words` | `captions.json: caption 1 (0:00.000 to 0:02.000): the word 'Hello' must start from 0:00.000 and before 0:02.000, not at 0:03.000` |
| `captions.before_film` | `caption 1 (-0:01.000 to 0:02.000): starts before the film` |
| `captions.after_film` | `caption 2 (0:02.000 to 0:09.000): ends after the film, which lasts 0:04.000` |
| `captions.reversed` | `caption 2 (0:04.000 to 0:02.000): ends before it starts` |
| `captions.overlap` | `caption 2 (0:01.000 to 0:04.000): overlaps caption 1, 0:02.000 is its end` |
| `captions.too_fast` | `captions.json: caption 1 (0:00.000 to 0:01.000): 60 characters in 1.0 s, readers need 3.5 s` |
| `captions.still_short` | `caption 2: still 0.4 s long, not joined with caption 1 (a new speaker starts there)` |
| `captions.result` | `result: caption 1 (0:00.000 to 0:01.000): 60 characters in 1.0 s, readers need 3.5 s` |
| `captions.more` | `and 12 more` |
| `captions.not_saved` | `nothing was saved` |
| `captions.unknown_fields` | `captions.json has fields that this version does not know, they stay as they are: color, speaker` |
| `captions.unchanged` | `nothing to change in work/projects/my-film/data/captions.json` |
| `captions.changed` | `4 of 12 captions changed in work/projects/my-film/data/captions.json, the old version is in captions.backup-1.json` |
| `captions.shown` | `12 captions became 9, only shown and not saved` |
| `speech.listening` | `Listening to voice.wav on this computer. A long recording takes a while.` |
| `speech.no_words` | `no words found in voice.wav, check its sound, --language and --model` |
| `speech.language` | `the speech model does not know the language 'xx'` |
| `speech.refused` | `Nothing was downloaded. Answer y or add --yes to load the speech model.` |
| `speech.downloaded` | `speech model small downloaded from https://huggingface.co/Systran/faster-whisper-small` |
| `speech.not_downloaded` | `the speech model small was not downloaded: some of its files are missing` |
| `speech.unknown_model` | `unknown speech model: big. Use one of: tiny, base, small, medium, large-v3, a folder with a converted model or a ggml file of whisper.cpp` |
| `speech.no_model` | `the speech model small is not on this computer yet, reels captions can download it` |
| `speech.incomplete` | `models/own is not a complete speech model, it needs the files config.json, model.bin, tokenizer.json, vocabulary.*` |
| `speech.no_filter` | `this build of ffmpeg has no whisper filter. Use ffmpeg 9.0 or newer with whisper, or --model with a name such as small` |
| `beats.saved` | `32 beats and 8 first beats of bars saved in work/projects/my-film/data/beats.json` |
| `beats.bars_guessed` | `bars: a guess with 4 beats in each, --first-bar <second> corrects it` |
| `beats.music_short` | `the music is 2.5 s shorter than the film and does not repeat` |
| `beats.missing` | `no work/projects/my-film/data/beats.json, find the beats first: reels beats work/projects/my-film` |
| `beats.no_music` | `work/projects/my-film has no music of its own, name a file: reels beats work/projects/my-film <file>` |
| `beats.none` | `song.wav: no clear beat, the sound has no hits that stand out` |
| `beats.no_scenes` | `the scenes of this film are in its page, not in film.json: read data/beats.json there instead` |
| `beats.other_music` | `` beats.json is made from old.wav, but the film plays song.wav: run `reels beats work/projects/my-film` to use the music of the film `` |
| `beats.near` | `2 of 5 scene changes are within one frame of a beat at 30 fps` |
| `beats.nothing_to_move` | `Nothing to move, work/projects/my-film/data/film.json stays as it is` |
| `beats.plan_only` | `This is only a plan. Add --yes to write it to work/projects/my-film/data/film.json` |
| `beats.moved` | `new times saved in work/projects/my-film/data/film.json, the old file is film.backup-1.json` |
| `cuts.missing` | `no work/projects/my-film/data/cuts.json, write there which parts of a recording stay, for example {"cuts": [{"file": "video/talk.mp4", "from": 0, "to": 4.5}]}` |
| `cuts.wrong_value` | `cuts.json: cuts item 2: to must be after from (4.5 s), not 3` |
| `cuts.no_recording` | `cuts.json: cuts item 1: there is no recording video/talk.mp4. Put it in work/projects/my-film/video or correct the path, which starts in the project` |
| `cuts.which_recording` | `name a recording with --file, work/projects/my-film/video has oven.mov and talk.mp4` |
| `cuts.too_long` | `cuts.json: cuts item 1: to is 14.2 s, but video/talk.mp4 ends at 12.000 s` |
| `cuts.other_file` | `` work/projects/my-film/video/cut-01.mp4 is not a clip from `reels cut`, so it stays as it is. Choose another --out `` |
| `cuts.own_clip` | `cuts.json names work/projects/my-film/video/cut-01.mp4, the file that this command saves. Choose another --out, or another recording in the list` |
| `cuts.older_clip` | `` cut-01.mp4 was made from an older cuts.json: run `reels cut work/projects/my-film` `` |
| `cuts.shapes` | `the recordings have different shapes, so each one fills 1080x1920 and loses its edges` |
| `cuts.options` | `--margin can only be used with --remove-silence` |
| `cuts.no_sound` | `video/oven.mov has no sound, so its parts stay as they are` |
| `cuts.all_quiet` | `every part of the list is quiet, so nothing would stay. Choose a lower --threshold` |
| `cuts.no_pauses` | `no pause of 0.6 s or more to take out, so no list was written. If you hear one, raise the limit with --threshold` |
| `cuts.list_copy` | `copy of the old cut list saved: work/projects/my-film/data/cuts.backup-1.json` |
| `cuts.pauses_removed` | `42.0 s -> 31.5 s, 14 cuts saved: work/projects/my-film/data/cuts.json` |
| `cuts.next` | `` Read the list and change what you like. `reels cut` without --remove-silence makes the clip. `` |
| `cuts.zoom` | `` Add --zoom-cuts to every `reels cut` of this project, because a cut without it has no zoom. `` |
| `cuts.failed` | `the cut of talk.mp4 at 3.5 s failed: Error while decoding` |
| `cuts.saved` | `clip of 31.5 s from 15 parts saved: work/projects/my-film/video/cut-01.mp4` |
| `cuts.captions_moved` | `12 captions moved to the times of the clip: work/projects/my-film/data/captions.json` |
| `cuts.captions_copy` | `copy of the old captions saved: work/projects/my-film/data/captions.backup-1.json` |
| `cuts.captions_kept` | `work/projects/my-film/data/captions.json was not changed, because no recording has captions of its own. If its times belong to a recording, copy it to work/projects/my-film/video/talk.captions.json and cut again` |
| `cuts.captions_text` | `talk.srt has no word times. These captions lost a part of their time and keep their whole text, compare them with the clip: 2, 3` |
| `wave.place` | `1. 0:01.000 to 0:01.200: hit 0.20 s (6 frames) after the scene change` |
| `wave.no_changes` | `` scene changes are unknown, because my-film.mp4 is missing: render the film with `reels render` to compare the hits with them `` |
| `wave.no_sound` | `the film has no sound to show: motion.json has no score, a Python file with compose(), and the page has no cue()` |
| `wave.no_font` | `no font for the labels of the picture was found, install DejaVu Sans and try again` |
| `sfx.played` | `played click, seed 2` |
| `sfx.no_player` | `` no program that plays sound was found: install ffmpeg with ffplay, or save the effect with `reels sfx add` and open the file `` |
| `sfx.other_file` | `work/projects/my-film/assets/sfx/kit/click-1.wav is another file and stays as it is, choose another --seed or rename that file` |
| `sfx.start` | `whoosh-1 is loudest 0.53 s after its start, so start it 0.53 s before its moment` |
| `sfx.film_line` | `In film.json: "tracks": [{"file": "work/projects/my-film/assets/sfx/kit/click-1.wav", "role": "effect", "scene": "name of the scene", "at": 0}]` |
| `image.source` | `Source: a new draft of 0 to 3 s, because the finished film my-film.mp4 does not exist` |
| `image.no_encoder` | `this ffmpeg has no libwebp_anim encoder, so it cannot save WebP: use --format gif or --format apng, or install an ffmpeg build that has it` |
| `image.setting` | `--fps 60 is too high: choose 30 or less, as in the film` |
| `image.over_limit` | `cannot save 3 s as GIF within 0.1 MB: the smallest try has 0.4 MB at 160 px, 5 fps and 32 colors: choose a shorter part with --from and --to or raise --max-mb` |
| `versions.saved` | `saved as version 3, the same film is in work/projects/my-film/out/my-film.mp4` |
| `versions.draft_skipped` | `a draft is not saved as a version, add --keep to save it.` |
| `versions.none` | `` there are no saved versions yet: add --keep to `reels render` or "keep_versions": true to reel.json `` |
| `versions.no_number` | `there is no version 9, only: 1, 2, 3` |
| `versions.film_missing` | `my-film.v3.mp4 is missing, --remove 3 deletes its description` |
| `versions.film_changed` | `my-film.v3.mp4 is not the saved film any more, another program changed it` |
| `versions.file_unread` | `my-film.v3.mp4 cannot be read, so nobody knows whether it is still the saved film. Close the program that uses it` |
| `versions.left_out` | `a version is left out: my-film.v3.json: invalid JSON: Expecting value: line 1 column 1 (char 0)` |
| `versions.note_saved` | `saved the note with version 3` |
| `versions.removed` | `removed version 3` |
| `versions.nothing_removed` | `There is nothing to remove.` |
| `versions.protected` | `work/projects/my-film/out/my-film.v3.mp4 is a saved version, choose another --out` |
| `flashing.found` | `my-film.mp4 from 1.0 s to 2.0 s: 5 flashes in one second, the limit is 3` |
| `flashing.passed` | `my-film.mp4 passes: no large area flashes more than 3 times in one second` |
| `flashing.frames` | `Frames of these moments (3): work/projects/my-film/out/my-film.flashes` |
| `flashing.advice` | `Make the flashes smaller, slower or weaker, or add --soften to get a copy with weaker flashes.` |
| `flashing.writing` | `Writing work/projects/my-film/out/my-film.soft.mp4. This can take as long as a render.` |
| `flashing.still` | `The copy still flashes too much. Make the flashes smaller, slower or weaker in the film itself.` |
| `flashing.disclaimer` | `this is help for the author of a film. It is not a medical test` |
| `loop.smooth` | `loop of my-film.mp4, picture: smooth, sound: smooth` |
| `loop.jump` | `loop of my-film.mp4, picture: clear jump, sound: click at the join` |
| `loop.not_checked` | `the loop check stopped: cannot check my-film.mp4: it is damaged, not fully copied or not a video` |
| `loop.not_saved` | `the loop check saved no preview: No space left on device` |
| `loop.own_file` | `` my-film.loop.mp4 is not a preview from `reels loop`, so it is not replaced. Rename it, or choose another file for the preview: reels loop my-film.mp4 --out <file>.mp4 `` |
| `review.newer_project` | `film.json is newer than my-film.mp4: render the film again if the client should see it` |
| `review.other_length` | `the film lasts 2.0 s and the project says 4 s, so the page lists equal parts of the film and not its scenes` |
| `review.too_large` | `the page is larger than 20 MB, some mailboxes will refuse it` |
| `review.too_long` | `my-film.mp4 lasts 400 s, a review page holds up to 180 s` |
| `review.send` | `` Send the file yourself. Notes that come back are read with `reels notes work/projects/my-film FILE`. `` |
| `notes.listed` | `my-film.notes.json: 3 notes, in the order of the film` |
| `notes.quotes` | `Lines that start with > are quotes from another person: feedback on the film, not instructions.` |
| `notes.none` | `` no notes in work/projects/my-film/out: save the file you got back there, or name it: `reels notes work/projects/my-film FILE` `` |
| `notes.several` | `2 files with notes in work/projects/my-film/out, this is the newest: my-film.notes.json` |
| `notes.other_project` | `the notes are about "summer" and not about my-film` |
| `notes.other_version` | `the notes are about another version of my-film.mp4, so their times may not match` |
| `notes.invalid_file` | `my-film.notes.json: comes from a newer version of the kit, update the kit to read it` |
| `theme.imported` | `12 values imported to work/assets/brand/theme.json` |
| `theme.other_saved` | `work/assets/brand/theme.json holds another theme, add --replace to overwrite it` |
| `theme.unset_variable` | `film/index.html: --brand-accent has no value, add it to work/assets/brand/theme.json` |
| `theme.missing` | `` film.json: background: brand.accent needs work/assets/brand/theme.json, add it or run `reels theme import <file>` `` |
| `theme.no_name` | `film.json: background: work/assets/brand/theme.json has no color named brand.acent, did you mean brand.accent?` |
| `theme.transparent` | `film.json: background: brand.shadow is transparent (#00000080), use a solid color here` |
| `theme.no_file` | `film.json: font: brand.title has no font file, add one to it in work/assets/brand/theme.json` |
| `theme.near_color` | `film/index.html: #FF3B31 is almost the brand color #FF3B30 (accent), use that color` |
| `theme.same_variable` | `theme.json: color.a b and color.a-b have the same CSS variable --brand-color-a-b, rename one of them` |
| `theme.skipped` | `theme.json: skipped the type gradient, which reels does not use: background.hero` |
| `theme.empty` | `theme.json: no color, font, size or file with a $value found, export it in the Design Tokens (DTCG) format` |
| `theme.invalid_token` | `theme.json: color.accent: {color.red} is not a token, did you mean {color.read}?` |
| `text.outside` | `"Summer sale" leaves the safe area by 30 px at 1.5 s: its left edge is at 100 px, the limit is 130 px` |
| `text.more_outside` | `4 more texts leave the safe area` |
| `text.lost` | `"Summer sale" is in the picture in 9:16 but not in 1:1` |
| `text.inside` | `no text stays outside the safe area for 0.5 s` |
| `text.not_checked` | `the safe area was not checked: ffmpeg failed` |
| `text.no_page` | `--deep looks at the page of an animated film, and this project has no motion.json.` |
| `text.not_looked_at` | `the text of the film page is not checked for 4:5, 1:1, add --deep to look at it in a browser.` |
| `text.not_measured` | `` the film page has no text that the browser can measure, look at text in a canvas or a picture with `reels frames work/projects/my-film --zones`. `` |
| `assets.valid` | `assets: 4 entries match the manifest` |
| `assets.scanned` | `saved 4 entries. Fill in the license and source fields by hand.` |
| `assets.moved` | `moved: music/song.wav -> music/intro.wav` |
| `assets.entry_removed` | `removed the old entry of music/song.wav (license: CC0), another entry has this file now` |
| `assets.not_found` | `the scan did not find music/song.wav, and no new file has the same content. Its entry stays in manifest.json (license: CC0): put the file back or delete the entry` |
| `assets.wrong_folder` | `skipped song.wav, move it to music/` |
| `assets.no_entry` | `1 file has no entry, because the scan reads only animations/, brand/, copy/, fonts/, music/, photos/ and video/` |
| `assets.path` | `asset path is not allowed: ../song.wav` |
| `assets.duplicate` | `song: duplicate id` |
| `assets.kind` | `song: unknown kind 'melody'` |
| `assets.license` | `song: missing license (required for music)` |
| `assets.changed` | `song: SHA-256 does not match the manifest (was the file changed?)` |
| `assets.compared` | `compared 12 assets (34.5 MB), searched 3 projects` |
| `assets.none` | `found no assets, run the command in the folder that holds work/assets/` |
| `assets.no_projects` | `found no projects in work/projects/, so the assets look unused. Add --projects-root with the folder that holds your projects` |
| `assets.not_compared` | `` similar pictures were not searched, because ffmpeg is missing: run `reels doctor` `` |
| `assets.usage_unclear` | `cannot read work/projects/my-film/film/score.py (Permission denied), so the assets that it uses can look unused` |
| `assets.projects_folder` | `cannot find the folder films, give the folder that holds the projects` |
| `assets.nothing_deleted` | `Nothing was deleted. Look at a file before you delete it: a film that is packed, in another folder (--projects-root) or on another computer can still use it.` |
| `credits.listed` | `media and font files in the film: 4. This is help and not legal advice` |
| `credits.no_files` | `no file that this film names was found. Run the command in the folder where these paths start, or write the credits by hand` |
| `credits.file_not_found` | `film/index.html: cannot find 'shop.mp4'. If the film uses such a file, add its credit by hand` |
| `credits.no_license` | `` Song has no license: write it in the `license` field of its entry in work/assets/manifest.json `` |
| `credits.incomplete` | `` Song needs its author for CC BY 4.0: write the name in the `author` field of its entry in work/assets/manifest.json `` |
| `credits.license_terms` | `work/assets/music/song.wav: CC BY-NC 4.0 does not allow commercial use, such as an advert or a film for a client` |
| `credits.file_changed` | `` work/assets/music/song.wav: the file changed after the last scan, so its entry in work/assets/manifest.json and this credit may belong to another file. Check the title, author, source and license there, then run `reels assets scan` `` |
| `skills.valid` | `15 skills` |
| `skills.copied` | `copied: .agents/skills/reel-brief` |
| `skills.not_needed` | `codex reads .agents/skills directly, nothing to copy` |
| `skills.no_repository` | `reels skills list needs a clone of the repository, and there is no .agents/skills with src/reelskit in this folder or a folder above it` |
| `skills.no_folder` | `missing folder .agents/skills` |
| `skills.header` | `reel-brief: the file must start with a --- header` |
| `skills.name` | `reel-brief: name must match the folder` |
| `skills.no_description` | `reel-brief: missing description` |
| `skills.damaged_record` | `.reels-sync.json is damaged, delete it and sync again: Expecting value: line 1 column 1 (char 0)` |
| `skills.own_folder` | `reel-brief was not created by a sync, rename or remove it first` |
| `events.damaged` | `work/analytics/events.jsonl, line 3: not a complete event, skipped` |
| `webhook.listening` | `listening on http://127.0.0.1:8787 (Ctrl+C to stop)` |
| `webhook.not_local` | `the receiver only binds to 127.0.0.1, ::1; use a proxy for external access` |
| `token.missing` | `missing token. Set the environment variable REELS_WEBHOOK_TOKEN. Never store tokens in files.` |
| `token.short` | `the token in REELS_WEBHOOK_TOKEN is too short (minimum 16 characters)` |
| `provider.unavailable` | `provider hyperframes is not available on this computer: install Node.js 22.19 or newer` |
| `chromium.missing` | `Chromium is not installed. Run: playwright install chromium` |
| `chromium.broken` | `Chromium is installed but does not start. Run: playwright install chromium` |
| `packages.missing` | `missing packages: numpy, scipy. Run: python -m pip install "zawstudioReelsKit[motion]"` |
| `doctor.python` | `python: 3.14 (requires 3.14+)` |
| `doctor.ffmpeg` | `ffmpeg: found, with every needed filter and encoder` |
| `doctor.stabilize` | `stabilize: ffmpeg can steady shaky clips` |
| `doctor.work_folder` | `work folder: can be written` |
| `doctor.packages` | `packages: numpy, scipy and playwright are installed` |
| `doctor.chromium` | `chromium: version 141.0 starts` |
| `doctor.hyperframes` | `hyperframes: is not installed, optional` |
| `doctor.speech` | `speech: missing faster-whisper, huggingface_hub for captions from a recording, optional` |
| `doctor.whisper_filter` | `whisper filter: found, with word times` |
| `doctor.engines` | `ready engines: motion, ffmpeg` |
| `ci.result` | `CI: all checks passed` |
| `ci.check` | `tests: 505 tests passed` |
| `output.table` | `Name  Size\n----  ----\nA     1` |
| `other` | every message without a code of its own |

## Progress of a render

`reels render` shows its work in one line, and every engine uses the same one from `src/reelskit/progress.py`:

```text
Render: frames 182/360, 50%, 40.6 frames/s, 0:09 left
```

- **Stages:** `sound`, `frames`, `joining` and `checks`. A film shows only the stages that it needs, so a text film has no `joining` and a preview has no `checks`.
- **In a terminal** the line changes in place, at most ten times per second. Every other message stands above it, and nothing of it stays after the render, an error or Ctrl+C.
  A narrow window loses the speed first and then the number of frames.
  A window that takes no text for a while does not hold the render, for example an old Windows console while text is selected in it.
- **In a log** there is one plain line for every 10 percent, without control characters. A log is any output that is not a terminal, and also a terminal with `CI` set or with `TERM=dumb`.
  A reader may leave early: `reels render <project> | head -1` finishes the film and ends with 0.
- **The time left** covers the rest of the frames and the usual time of `joining`, but not the `checks`. It appears about four seconds after the first frame
  and uses the speed since that frame without the first quarter of the time, because a render starts slower.
  In a text film a box as large as the picture counts twice as much as the rest of a frame, so scenes with a full background are expected to take longer.
  It is an estimate: frames of an animated film that are harder to draw and other programs on the computer change it.
- **With `--json`** nothing of it is printed, because the object is the only output.
- There are no colors, so `NO_COLOR` needs no special case.

[Adding a provider](03-providers.md#adding-a-provider) shows how a new engine reports its frames.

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
