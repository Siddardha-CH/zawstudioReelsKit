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

- Animated films from HTML, SVG and WebGL, with motion blur
- Simple text films with fades and a soundtrack
- 24 to 60 fps in 720p, 1080p and 4K, with a recommendation for your content
- Original music and sound effects, mastered to −14 LUFS
- Your own music or voice, and captions imported from SRT
- Checks of loudness, caption timing, margins and the places that apps cover
- Previews of one part of a film and sharp cover images
- Optional rendering of [HyperFrames](docs/architecture/03-providers.md#hyperframes-optional-tested) projects
- 17 [agent skills](docs/skills.md) for Codex and Claude Code
- Signed webhooks and a local event log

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
| `reels check <project>` | checks the settings, the safe margins and the places that apps cover |
| `reels recommend <project>` | suggests fps and size, with reasons |
| `reels profiles` | lists the content, size, quality and platform choices |
| `reels captions <project> file.srt` | imports captions and checks their timing |
| `reels frames <project>` | saves a sheet of frames to review before the render |
| `reels render <project>` | renders the film to MP4 |
| `reels render <project> --from 4 --to 8` | renders only a part of the film to a separate preview file |
| `reels cover <project> --at 2.5` | saves one sharp frame as a cover image |
| `reels loudness <file>` | measures the loudness of a finished film |
| `reels skills list` | lists the agent skills |
| `reels skills sync --agent claude-code` | copies the skills for Claude Code (Codex reads them directly) |
| `reels assets scan` | records shared files from `work/assets/` |
| `reels assets verify` | finds missing or changed shared files |
| `reels events` | shows the latest local events |
| `reels webhook serve` | starts the local webhook receiver |
| `reels ci` | runs all project checks |
| `reels version` | shows the version |

`<project>` is a folder, for example `work/projects/summer-in-gdansk`. You can choose the output yourself:

```sh
reels render work/projects/summer-in-gdansk --fps 60 --size 4k --quality master
```

Add `--help` to any command to see its options. For everything else, see the [documentation](docs/architecture/README.md).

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
