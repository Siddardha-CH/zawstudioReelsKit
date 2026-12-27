<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/logo-dark.svg">
    <img src="docs/assets/logo-light.svg" alt="ZAWStudio" width="120">
  </picture>
</p>

<h1 align="center">ZAWStudio Reels Kit</h1>

<p align="center">
  Make vertical 9:16 reels with an AI agent, from the first idea to a finished MP4.<br>
  Free, open source and running on your own computer.
</p>

<p align="center">
  <a href="https://github.com/zawstudiodev/zawstudioReelsKit/releases/latest"><b>Download</b></a> ·
  <a href="#what-works">What works</a> ·
  <a href="#install">Install</a> ·
  <a href="#examples">Examples</a> ·
  <a href="#commands">Commands</a> ·
  <a href="#contributing">Contributing</a>
</p>

## What works

- Animated films from HTML, SVG and WebGL, with motion blur and video clips
- Text films with several texts, video clips and captions
- 24 to 60 fps in 720p, 1080p and 4K, with a recommendation for your content
- Original music and sound effects, or your own voice with music that goes down while you speak
- Captions from SRT, WebVTT and ASS, with tools to move and join them
- One look of your brand for all films
- Checks of loudness, captions, margins, flashing, loops and black or frozen parts
- Sheets of frames, sharp covers and short GIF or WebP previews
- A review page on which your client writes notes
- Saved versions of a film, and credits with licenses
- Optional rendering of [HyperFrames](docs/architecture/03-providers.md#hyperframes-optional-tested) projects
- 17 [agent skills](docs/skills.md) for Codex and Claude Code
- JSON output of every command, signed webhooks and a local event log

Nothing is ever published for you. Your projects and films stay in the private `work/` folder, which git ignores.

## Install

You need Python 3.14 and ffmpeg. Download `zawstudioReelsKit.zip` from the [latest release](https://github.com/zawstudiodev/zawstudioReelsKit/releases/latest) and unzip it, open a terminal in its folder and run the commands for your system.

### Windows

Use Command Prompt. After the first two commands, close it and open it again in the same folder.

```bat
winget install Python.Python.3.14
winget install Gyan.FFmpeg

py -3.14 -m venv .venv
.venv\Scripts\activate
python -m pip install -e ".[motion]"
playwright install chromium
reels doctor
```

### macOS

Uses [Homebrew](https://brew.sh). The plain `ffmpeg` formula cannot draw text, so the kit needs `ffmpeg-full`.

```sh
brew install python@3.14 ffmpeg-full
brew link --overwrite --force ffmpeg-full

python3.14 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[motion]"
playwright install chromium
reels doctor
```

### Linux

For Ubuntu 26.04 or newer. On other systems, install Python 3.14 and ffmpeg with your package manager.

```sh
sudo apt update
sudo apt install python3.14-venv ffmpeg

python3.14 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[motion]"
playwright install --with-deps chromium
reels doctor
```

### Check that it works

`reels doctor` names every missing part with the command that installs it. It should end with `ready engines: ffmpeg, motion`. This renders the sample animation to `work/sample.mp4`:

```sh
reels render templates/project --quality draft --out work/sample.mp4
```

In every new terminal, run the `activate` line again before you use `reels`.

### Your first film

A new project already has a short sample film, so you can render it at once:

```sh
reels init summer-in-gdansk
reels render work/projects/summer-in-gdansk
```

Then fill in `brief.md`, change the animation in `film/` and run `reels check work/projects/summer-in-gdansk` before the next render.

## Examples

Two finished films show how scenes, sound and settings work together: a text film and an animated film with its own music. Both render with one command and are free to reuse. See [examples](examples/README.md).

```sh
reels render examples/animated-film
```

## Commands

| Command | What it does |
|---|---|
| `reels doctor` | checks what your computer needs to render films |
| `reels init <name>` | creates a new project with a sample film in `work/projects/` |
| `reels list` | lists your projects with the last render and the last check |
| `reels check <project>` | checks the settings, the safe margins and the places that apps cover |
| `reels check <project> --deep` | also opens an animated film and measures where its texts are |
| `reels recommend <project>` | suggests fps and size, with reasons |
| `reels profiles` | lists the content, size, quality and platform choices |
| `reels theme import <file>` | saves the colors and fonts of your brand for all films |
| `reels captions <project> file.srt` | imports captions from SRT, WebVTT or ASS and checks their timing |
| `reels captions <project> --export srt` | saves the captions as an SRT or WebVTT file, for apps where viewers switch them on |
| `reels beats <project>` | finds the beats of the music, so that scenes change on them |
| `reels frames <project>` | saves a sheet of frames to review before the render |
| `reels watch <project>` | checks the project and refreshes that sheet after each saved change |
| `reels render <project>` | renders the film to MP4 |
| `reels render <project> --from 4 --to 8` | renders only a part of the film to a separate preview file |
| `reels cover <project> --at 2.5` | saves one sharp frame as a cover image |
| `reels preview-image <project>` | saves a short GIF, WebP or APNG of the film |
| `reels wave <project>` | saves a picture of the sound with the scene changes |
| `reels loudness <file>` | measures the loudness and the peaks of a finished film |
| `reels flashing <file>` | searches a finished film for dangerous flashing |
| `reels loop <file>` | checks if a film loops smoothly |
| `reels versions <project>` | lists the saved versions of a film |
| `reels review <project>` | saves a page with the film for the notes of your client |
| `reels notes <project>` | shows the notes that came back |
| `reels credits <project>` | writes the credits and licenses of the files in a film |
| `reels skills list` | lists the agent skills |
| `reels skills sync --agent claude-code` | copies the skills for Claude Code (Codex reads them directly) |
| `reels assets scan` | records shared files from `work/assets/` |
| `reels assets verify` | finds missing or changed shared files |
| `reels assets report` | finds equal, similar and unused shared files |
| `reels events` | shows the latest local events |
| `reels webhook serve` | starts the local webhook receiver |
| `reels ci` | runs all project checks |
| `reels version` | shows the version |

`<project>` is a folder, for example `work/projects/summer-in-gdansk`. You can choose the output yourself:

```sh
reels render work/projects/summer-in-gdansk --fps 60 --size 4k --quality master
```

Add `--help` to any command to see its options, or `--json` to get one JSON object for scripts and agents. For everything else, see the [documentation](docs/architecture/README.md).

## Contributing

Ideas, bug reports and pull requests are welcome.

1. Fork the repository and create a branch.
2. Make your change and run `reels ci`.
3. Open a pull request. Every commit becomes your line in **What's Changed**, so write one clear sentence in each.

The full guide is in [CONTRIBUTING.md](CONTRIBUTING.md). The code is available under the [MIT license](LICENSE). The ZAWStudio name and logo are not part of that license.

---

<p align="center">
  <a href="https://zawstudio.dev">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="docs/assets/logo-dark.svg">
      <img src="docs/assets/logo-light.svg" alt="ZAWStudio" width="56">
    </picture>
  </a>
  <br>
  <a href="https://zawstudio.dev"><b>zawstudio.dev</b></a>
</p>
