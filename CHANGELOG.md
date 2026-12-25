# Changelog

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and versions follow [SemVer](https://semver.org/). Changes that wait for the next release are in [`changelog/`](changelog/).

## [Unreleased]

## [0.2.1] - 2026-12-25

### Added

- The issue menu on GitHub has a **Question** form, which replaces the link to the switched-off Discussions.

### Changed

- Every changelog entry waits in its own file in `changelog/`, so two pull requests no longer cause a conflict in `CHANGELOG.md`. `python scripts/changelog.py` prints the waiting entries, and a release moves them to `CHANGELOG.md`.
- A pull request is merged as one commit named after its title. The names of its single commits are no longer checked, and the release notes list one line for every pull request.

### Fixed

- A text film accepts music or a voice from a file that does not store its length, such as a WebM recording from a browser. Before, the render stopped with "could not convert string to float: 'N/A'".
- `reel.json`, `film.json`, `motion.json`, `captions.json`, `manifest.json` and `events.jsonl` are read normally when Windows PowerShell 5.1 or an editor saved them with a hidden UTF-8 mark (BOM), instead of `invalid JSON: Unexpected UTF-8 BOM`. A file in another encoding, such as the UTF-16 that `>` makes in PowerShell 5.1, gets a message that asks for UTF-8. The kit saves its own files without the mark.
- `reels check` and `reels captions` refuse a caption in `captions.json` that has no text or starts before the film. Before, both said that its time is correct.
- `reels captions <folder> file.srt --replace` works also when the old `captions.json` is damaged. Before, the damaged file blocked its own replacement.
- `reels skills list`, `reels skills sync` and `reels ci` find the clone from any of its subfolders, and outside a clone they say that they need one.
- The table of `film.json` fields in the pipeline documentation shows the `composition` row again.
- Ctrl+C ends every command with the warning `stopped by the user` and exit code 130 instead of a Python traceback. `reels webhook serve` still ends with exit code 0.
- `reels render .` names the film and its events after the project folder. Before, the film was saved as `out/.mp4` and the events had an empty project name.
- A damaged, half-copied, empty or locked clip in `video/` no longer stops `reels render`, `reels cover` and `reels recommend`: they warn with its name and the reason, and the other clips decide the recommendation. `reels cover --size` no longer reads the footage of a `motion.json` film.
- `reels events` shows the good events when a line of `events.jsonl` is damaged, for example by a power cut, and warns with the file and the line number. The next event starts on a new line after an unfinished one.
- A damaged `manifest.json` in the assets ends with one `[FAIL]` line that names the file, the entry and the field, and exit code 2, instead of a Python traceback. `reels ci` reports it as a failed assets check.
- An endless loop in the `seek` of a film page stops the render after 30 seconds with a message that names the moment of the film. Before, `reels render`, `reels frames` and `reels cover` waited for ever.
- The tests of the examples pass when they are started from any folder.
- Colors in text films match their hex values. Every engine now writes BT.709 colors and tags them in the file, covers of text films keep the exact hex value, and an HDR clip in a HyperFrames page no longer changes the colors of the whole film.
- `reels check` and `reels render` warn when `reel.json`, `motion.json` or `film.json` hold different film lengths, and `reels render` also compares the length set in the film page. The `duration` in `motion.json` must be from 3 to 180 seconds, as in `film.json`.
- `reels frames` makes the same project checks as `reels render` and `reels cover`: a missing film page is reported at once instead of after 30 seconds, and a project with only `film.json` gets a clear message.
- `reels assets scan` skips dotfiles, files inside hidden folders such as `.cache/`, `Thumbs.db` and `desktop.ini`.
- `reels render` refuses `--provider` for `motion.json` and `--workers` for `film.json` with exit code 2 instead of ignoring them, says which file it renders when a project has both, and its help names the engine each option belongs to.
- `reels webhook serve` answers `408` and closes the connection when a whole request does not arrive within 5 seconds, instead of waiting without an end. A sender that breaks off no longer causes a Python traceback, and the answers `400` and `413` also reach a sender that is still sending.
- Render and doctor recognize the source root when opened through a Windows junction (#156).
- A render that fails or is stopped with Ctrl+C keeps the previous film and leaves no unfinished file in `out/`. `reels render` replaces the old film only when the new one is complete, and explains when it cannot replace a film that is write-protected or open in another program.
- `reels check` refuses a logo that leaves the frame at the bottom or has a `w` of zero or less, and names its size and place. It prints `[WARN]` with both scene numbers and the time when the texts of two scenes overlap.
- `reels loudness` and the check after `reels render` say when the file does not exist (exit code 2), when it has no sound track and when its sound track is silent (exit code 1), instead of printing raw ffmpeg text or `-inf LUFS`.
- `reels check` refuses an `audio_lufs` that ffmpeg cannot make, so it must be from -70 to -5. Before, the check passed and the render stopped with a raw ffmpeg error.
- `reels assets scan` keeps every field that you added to `manifest.json`, such as an author or a note. Before, it deleted them without a word.
- `reels check`, `reels render` and `reels cover` refuse a text film when a font does not have every character of the text, and list the missing characters with the scene and the font, instead of leaving empty boxes in the picture. `reels captions` and `reels check` warn about characters of the captions that the fonts of the film do not have.
- `reels render`, `reels frames` and `reels cover` say that Chromium is not installed and give the command for your system. Before, they ended with a traceback or a message without that command.
- `reels render`, `reels frames` and `reels cover` stop when a picture, font, script, style or data file of an animated film cannot be loaded, and name every missing file with its status, for example `cannot load missing.png (status 404)`. Before, the film was made without the file and no error was shown.
- Mono sound from `compose()` in `score.py` plays at the right speed on both channels. `write_wav`, `master` and `loudness` accept `(samples,)`, `(samples, 1)` and `(samples, 2)` and refuse other shapes, empty sound for a WAV file and NaN or infinite values with a clear message.
- Render and doctor quote the motion extra and only suggest an editable install from the kit's source root (#63).
- `reels assets scan` recognizes a renamed or moved file by its content, keeps its license, source, tags and id, and prints `moved: music/song.mp3 -> music/theme.mp3`. An entry that you filled in stays in the manifest with a `[WARN]` when its file is gone, and never disappears without a message.
- A wrong `--out` stops `reels render` and `reels frames` at once instead of after the whole render: `render` needs a name that ends with `.mp4` and `frames` one that ends with `.png`. A folder given as `--out` gets its own message, also in `reels cover`, which checks the name of its `--grid` picture too.
- An animated film renders from a folder with `#`, `%` or `?` in its name. Before, `reels check` passed and the render stopped after 30 seconds with "the film page did not start".
- `reels render`, `reels frames` and `reels cover` no longer wait for ever for an animated film whose `ready` never finishes. They stop after 30 s and list the requests that are still open, and a rejected `ready` gives its reason instead of a Python traceback. A page that does not load within 30 s because of a slow script or picture is explained in the same way.
- `reels check` refuses unknown fields and wrong types in `reel.json`, also inside `elements` and `lines`, and names the closest field for a typing error in every project file. `loudness_lufs` in `reel.json` is no longer required, because no command reads it: the loudness target of a film is `audio_lufs` in `motion.json` or `film.json`.
- `reels init` creates a project with a short sample film, so `reels render` works at once, and prints the next steps: render it, fill in `brief.md`, change the animation in `film/` and run `reels check`. `reels check` warns when a project has no film file or has both `motion.json` and `film.json`.
- `reels webhook serve` accepts each signed request once: the same signature again gets `409` and writes no event. A new event needs a new signature, so give it a new timestamp or something unique in `data`.
- Text in `film.json` with `fade_s: 0` is fully visible from the first frame of its scene, so the film and a cover saved at 0 s no longer start empty. When one scene ends and the next starts at the same second, that frame shows only the new scene.
- `reels check` and `reels render` refuse a text film with an empty `scenes` list, a text that is too small or too large, a text outside the frame, and a fade that is negative or longer than its scene. Each message names the scene, the field and the accepted range.
- A mistake in the `score` of an animated film gives a short message with the file, the line and the reason instead of a traceback, and `reels check` refuses a score that is not a Python file, such as an MP3.
- `delay()` refuses a delay shorter than one sample with a clear `ValueError` instead of a NumPy error, and a `sidechain()` hit before zero lowers the start of the music with the rest of its curve.
- The quick start on the project site installs everything an animated film needs, with the same commands as the README, and its button opens the repository.
- A skill request sent with the form on GitHub gets the label `area: skills` again.
- `reels skills` reads a `SKILL.md` saved with a byte order mark, quoted values and every `>` or `|` block. Before, it reported a missing header or a wrong name, or showed the `>` sign in the description.
- `reels assets scan` names every file outside the folders it reads, such as `loose.png` or `pictures/a.png`, in a `[WARN]` line that says where to move it. Before, it skipped them without a word.
- `split()` in `motion.js` keeps each character a person sees in one piece: emoji with skin tones, families and flags, and letters with combining accents such as Polish letters written in two parts.
- Ctrl+C during an animated render ends it within five seconds, removes the temporary files and records the reason `stopped by the user`. When one of the browsers fails, the others stop at once instead of finishing their part of the film. When ffmpeg fails in the middle of a render on Windows, its message is shown instead of `Invalid argument`.
- The webhook receiver accepts an event whose project name ends with half of an emoji, which happens when a sender cuts a long name. Before, it closed the connection without an answer and lost the event.
- An animated film renders when the temp folder path has an apostrophe, a space or letters such as ż.
- A damaged logo in a text film no longer makes the render wait for ever. `reels render` and `reels cover` stop with a short message. A GIF logo now works too.
- `reels webhook serve` refuses a port outside 0 to 65535 with a clear message instead of a traceback, and `--port 0` prints the real port the server listens on.

## [0.2.0] - 2026-12-23

The first published version. It includes 0.1.0, which was never released on its own.

### Added

#### Films
- `reels render`: renders a film to MP4 and measures its loudness afterwards.
- Text films from `data/film.json`, drawn with ffmpeg, with scenes, fades and a soundtrack.
- Animated films from `data/motion.json` with HTML, SVG and WebGL animation, motion blur and up to 60 fps.
- `composition` in `film.json`: renders a HyperFrames project (HTML and GSAP) with `reels render`, `reels cover` and previews. HyperFrames is optional and installed separately.
- `reels render --from 4 --to 8`: renders one part of a film with its sound to a separate preview file.
- `reels cover --at 2.5`: saves one sharp frame as a PNG or JPEG cover, and `--grid` shows how a 3:4 profile grid crops it.
- `reels frames`: a sheet of frames for review.
- `examples/`: a text film and an animated film with its own music, free to reuse, with a brief, settings, captions and licenses.

#### Frame rate, size and quality
- `reels render --fps --size --quality`: 24 to 60 fps, 720p, 1080p or 4K, and `draft`, `standard` or `master` quality.
- `reels recommend`: suggests fps and size from the content type, the platform and the footage, with reasons.
- `reels profiles`: lists all choices.
- Footage analysis that finds repeated frames in clips saved as 60 fps and warns about clips too small for a full-screen crop.
- A note before the render when a size breaks a platform limit, and a file size check after it.

#### Sound and captions
- `reelskit.sound`: music and effect synthesis, a limiter and mastering to −14 LUFS.
- `audio` in `film.json`: your own music or voice with a start, fades and volume, brought to the loudness target. `reels check` warns when it has no license entry.
- `reels loudness`: measures the loudness of a finished file.
- `reels captions <project> file.srt`: imports captions and finds overlaps, text without a time, captions past the end of the film and text that is too short on screen to read. `captions()` in `motion.js` shows them with highlighted words.

#### Projects and checks
- `reels init`: creates a project in `work/projects/` with the folders `assets/`, `data/`, `film/`, `out/` and `video/`, a working sample animation and options for the content and platform.
- `reels check`: checks the settings of a project and the 130 px margin.
- `y` and `height` for the elements in `reel.json`: `reels check` finds titles and captions that Instagram, TikTok or YouTube cover with their interface, and `reels frames --zones` shades those places.
- `reels doctor`: checks Python, ffmpeg, the motion packages, Chromium and write access, and prints the install command for each missing part.
- `reels ci`: runs the tests and checks the code, skills, projects, examples and assets. It also checks that git tracks nothing from the private `work/` folder.
- `reels assets scan` and `reels assets verify`: a manifest of shared assets with checksums, sources and licenses.

#### Agents and integrations
- 15 agent skills: `reel-brief`, `reel-captions`, `reel-ci-runner`, `reel-hook-pacing`, `reel-loudness`, `reel-motion-design`, `reel-promo-film`, `reel-publish-copy`, `reel-quality-review`, `reel-render-settings`, `reel-safe-margins`, `reel-sound-design`, `reel-store-assets`, `reel-storyboard` and `reel-transitions-typography`.
- `reels skills list` and `reels skills sync --agent claude-code`.
- `reels events`: a local event log without personal data.
- `reels webhook serve`: a local receiver with an HMAC-SHA256 signature and a 300 s time window.
- Tokens from `REELS_<NAME>_TOKEN`, redacted in messages.

#### Repository
- CI on Linux, Windows and macOS: formatting, types, unit tests with coverage and a check of the package.
- Live tests that render real films and check their picture, sound and loudness.
- Installer test that runs the README commands on clean Windows, macOS and Linux machines.
- Workflows for security checks, contribution rules, labels and an automatic retry when GitHub has no free machine.
- Pull request descriptions in four sections: type of change, what changed, verification, and risk and security impact.
- Releases with the packages, `zawstudioReelsKit.zip`, checksums and notes that list every change with its author and pull request. They stop when the tag, package version and changelog do not agree.
- Issue templates, architecture documentation in `docs/architecture/` and a project page in `site/`.
- The package ships type information (`py.typed`).

### Changed
- The project is named `zawstudioReelsKit`.
- Python 3.14 is required, also in CI and releases.
- The whole project is in English: command output, errors, documentation, skills, templates and the project page.
- The README is shorter: logo, features, installation for Windows, macOS and Linux, commands and contributing.
- The package uses a `src` layout and is split by domain: `cli`, `project`, `film`, `motion`, `sound`, `agents`, `integrations`. Import paths changed, except for `reelskit.sound`.
- Projects, assets and the event log share one private `work/` folder instead of separate folders. `--projects-root` chooses another place for projects.
- Skills moved from `skills/` to `.agents/skills/`, and `reel-promo-film` covers the whole process with the new engine.
- The default frame rate is the recommended one, 30 fps for most reels, instead of 60 fps. `fps` in `motion.json` still wins.
- `fps` and `resolution` in `reel.json` accept `auto`, and new projects start with it.
- Motion blur density no longer depends on the frame rate, and still frames render faster.
- Both engines share one set of encoder settings, with a keyframe every two seconds and 48 kHz audio.
- `reels ci` check names are `tests`, `compile`, `skills`, `projects`, `assets` and `privacy`. Failures are labelled `[FAIL]`.
- `hatchling` builds the package, so `*.egg-info` no longer appears in the root folder.

### Fixed
- Commands that draw an animated film start at once on macOS. Before, each one could wait about 35 seconds for a DNS answer.
- An animated film no longer stops when Chrome refuses one screenshot, and a page that fails during the film gives a readable message.
- Animated films are drawn at the chosen size. Before, 4K was enlarged from a 1080p picture, so text looked soft.
- `reels frames --at` refuses a moment outside the film instead of saving an empty frame.
- `reels skills sync` removes skills and files that no longer exist in `.agents/skills` and leaves your own skills alone.
- `reels webhook serve --host ::1` listens on the IPv6 loopback address.
- The webhook answers 401 to a signature with non-ASCII characters and 400 to a body that is not UTF-8, instead of closing the connection.
- A failed or stopped render writes `render_failed` with the engine, the time and a short reason. Finished renders also record their time.
- `reels events --last 0` is refused instead of printing the whole log.
- `reels render --workers` refuses zero and negative numbers before the render starts.
- Mastering silence returns silence, and sound shorter than 0.4 s can be measured. Both returned NaN before.
- `reels assets scan` gives every file its own id, also when names repeat.
- `reels check` also reads `data/film.json` and reports broken JSON, missing or unknown fields, wrong values and missing files.
- A wrong value type in `motion.json` gives a message with the field and the expected type instead of a traceback.
- Text films draw `%` and other special characters exactly as written.
- The macOS instructions install `ffmpeg-full`, because the plain Homebrew `ffmpeg` cannot draw text.
- A film page with a script error is reported at once instead of after 30 seconds.
- `reels ci` no longer stops with an error when git is not installed.
- `reels assets scan` reads the `fonts/` and `photos/` folders and keeps the licenses and sources you entered.
- `reels ci` passes on a fresh clone when the assets exist only locally.
- Events reject `ip` only as a whole word, so `clip` and `description` are allowed.
- The webhook returns 401 for a bad signature and 400 for a bad body or `Content-Length` header.
