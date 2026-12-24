# Changelog

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and versions follow [SemVer](https://semver.org/).

## [Unreleased]

### Fixed

- Render and doctor quote the motion extra and only suggest an editable install from the kit's source root (#63).
- A damaged `manifest.json` in the assets ends with one `[FAIL]` line that names the file, the entry and the field, and exit code 2, instead of a Python traceback. `reels ci` reports it as a failed assets check.
- `reels events` shows the good events when a line of `events.jsonl` is damaged, for example by a power cut, and warns with the file and the line number. The next event starts on a new line after an unfinished one.
- `reels loudness` and the check after `reels render` say when the file does not exist (exit code 2), when it has no sound track and when its sound track is silent (exit code 1), instead of printing raw ffmpeg text or `-inf LUFS`.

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
