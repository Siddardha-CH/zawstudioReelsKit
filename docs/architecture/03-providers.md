# 03. Render engines

The project renders two kinds of films. `data/film.json` goes to a provider, `data/motion.json` goes to the `motion` engine.

## Provider interface

A provider turns a `FilmSpec` into an MP4. The interface is `RenderProvider` in `src/reelskit/film/providers.py`.

```python
class RenderProvider(Protocol):
    name: str
    setup: str

    def available(self) -> bool: ...

    def render(
        self, spec: FilmSpec, root: Path, out: Path, size: Size, quality: Quality, span: Span | None = None
    ) -> Path: ...

    def still(self, spec: FilmSpec, root: Path, frame: Span, out: Path, size: Size) -> Path: ...

    def stills(self, spec: FilmSpec, root: Path, frames: list[int], folder: Path) -> list[Path]: ...
```

`setup` tells the user how to install a missing program. `span` is a range of whole frames for `reels render --from --to`. The sound is cut at the same frames as the picture,
and its loudness is set for the whole film first, so a quiet part stays quiet in the preview. `still` saves one frame as PNG for `reels cover`, before any video compression.
`stills` saves many frames for `reels frames`: it gets their numbers, sorted and without duplicates, and returns one PNG of the layout size for each, in the same order.
The tiles and the shaded zones are added by `delivery/sheet.py`, which the `motion` engine uses too.

All engines take their encoder settings from `delivery/encoding.py`: H.264 High, `yuv420p`, CRF and preset from the quality,
a bitrate cap from the size, a keyframe every two seconds with closed GOPs, 48 kHz audio and `+faststart`.
See [13-render-settings.md](13-render-settings.md).

All engines write the film through `replacing(out)` from `delivery/output.py`. It gives them a temporary name in the same folder and moves that file over `out` only when the render ends well,
so a failed or stopped render keeps the previous film.

The last picture filter is shared too. `video_filter` converts RGB to limited range BT.709 and writes the tags `bt709` and `tv` into the file,
so a hex color is the same color in every engine and in every player that reads the tags. Rounding to 8-bit YUV moves it by a few levels at most.
A cover from `film.json` keeps the exact hex value, because it never becomes YUV.

## `ffmpeg` (ready, tested)

- Background: the `color` filter. Every layer is drawn in RGB, because the drawing filters convert hex colors to YUV with BT.601.
- Text: `drawtext` with `textfile`, one filter per line. `alpha=clip((t-S)/F\,0\,1)` fades it in, unless the fade is not longer than one frame.
  `enable=gte(n\,A)*lt(n\,B)` limits its time, where A is the first frame at or after the start of the scene and B the first one at or after its end.
  Scenes that touch therefore never share a frame and leave none empty.
- Boxes and logo: `drawbox` and `overlay` with the time limits of their scene.
- Clips: `film/clips.py` turns every video into RGB pictures at the size, the frame rate and the time of its scene, and `overlay` paints them above the background and below everything else.
  Each video is opened a moment before its part and cut by frame number, so the first picture is exact in the film, in a preview and in a cover.
  AVI files with B-frames start one or two pictures late, because AVI does not store when a picture is shown.
- Colors of clips: BT.601 and full range become BT.709. HDR (HLG and PQ) and wide colors such as Display P3 go through `zscale`, and `tonemap=mobius` darkens the highlights of HDR.
  White is 203 cd/m² and the brightest highlight 1000 cd/m², the reference levels of [Report ITU-R BT.2408](https://www.itu.int/pub/R-REP-BT.2408).
  A video without color tags counts as BT.601 up to 576 lines and below 1280 px of width, and as BT.709 above that, the [rule of libplacebo](https://raw.githubusercontent.com/haasn/libplacebo/master/src/colorspace.c).
  Both sources were checked on 2026-12-25. The kit does not recognize log recordings without tags and Dolby Vision profile 5, so save them with BT.709 colors first.
- Captions: the last layers, one `drawtext` per line with the same time limits and without a fade. The lines stand on a common baseline, so the text does not jump between captions.
  Boxes are filters of their own below all lines of the caption, so a box never covers the letters of the line above it.
- Long films: Windows limits a command to 32,767 characters. A filter graph above 30,000 characters, or 120,000 on other systems, goes to ffmpeg in a file.
  The option for it, [`-/filter_complex`](https://ffmpeg.org/ffmpeg.html#Options), needs ffmpeg 7.0 or newer (checked on 2026-12-25). Shorter graphs also work with older versions.
- Sound: your own track from `audio` and the clips with a `volume` above 0, each measured first and then brought to `audio_lufs`. A mix gets one gain and a limiter at the end.
  Without any own sound, two sine waves at 110 and 165 Hz.
- Voice with music: `silencedetect` finds the pauses of `voice`, the kit writes a volume curve with one value per millisecond, and `amultiply` applies it to `music`.
  A compressor (`sidechaincompress`) is not used, because its depth changes with the loudness of every word and it reacts only after the voice has started.
  With clips that have sound, the finished mix of both is one track next to the tracks of the clips.
- Positions and font sizes are multiplied by the output size, so text stays sharp in 4K.
- Fonts and texts are copied to a temporary folder, so a Windows drive colon cannot break the filter graph.
  Sound and clips are inputs, so they are read from their own place and never copied.
- Review sheet: one call draws the film once, and `select` after the last layer keeps the chosen frames by their number.
  One call for each frame would draw the film from its beginning every time.

Without `ffmpeg` in PATH the command prints a clear error instead of a traceback.

## `motion` (ready, tested)

A separate engine in `src/reelskit/motion/`. The film is a page that exposes `window.film` with `duration`, `ready` and `seek(t)`.

```mermaid
flowchart LR
    page[Film page] --> workers[Several headless browsers]
    workers --> blur[Average of samples = motion blur]
    blur --> segments[Segments]
    score[score.py] --> wav[WAV at −14 LUFS]
    segments --> mp4[MP4]
    wav --> mp4
```

- A frame depends only on time, so segments are rendered in parallel and in any order.
- `duration` in `motion.json` sets the length. A page with another `duration` gives a warning before the first frame, see [one film length](02-pipeline.md#one-film-length).
- The animation library `motion/runtime/motion.js` is available to the page as `/@reelskit/motion.js`.
- Its helpers `sequence` and `stagger` place named parts one after another and move a group in turn, see [`data/timeline.json`](02-pipeline.md#datatimelinejson).
- The page gets the colors, fonts, sizes and logos of the [brand theme](09-store-assets.md#brand-theme) as CSS variables such as `--brand-accent`.
- `ready` is a promise that the film waits for before the first frame. When it does not finish within 30 s,
  the command stops and lists the requests that are still open. The same limit applies to loading the page.
- `reelskit.sound` provides synthesis, buses, sidechain, a limiter and loudness measurement.
- The browser draws the page at the output size, and still frames skip the inner blur samples.
- A file that the page cannot load stops the render, for example `cannot load missing.png (status 404)`.
  Files needed at the start stop it before the first frame, and files that a later scene asks for stop it at that moment. Only a missing `favicon.ico` is ignored.
- The file server binds to `127.0.0.1` and runs only during a render. It opens only the project, `work/assets/` and the folders in `allow_folders`,
  see [what a film page can read](11-security-privacy.md#what-a-film-page-can-read).
- The page cannot reach the internet or another local server, unless `allow_network` in `motion.json` names the address, see [network access](11-security-privacy.md#network-access-of-a-film-page).
- Ctrl+C ends a render within five seconds: the workers stop, the browsers and `ffmpeg` of the render are closed, and the temporary files are removed. When one worker fails, the others stop too.
- It needs `ffmpeg`, `numpy`, `scipy`, `playwright` and Chromium.

### Curves and springs

A curve turns the progress of a movement, from 0 to 1, into the part of the way that is done. `tween(t, at, duration, curve)` and the keys of `track(t, keys)` accept every curve of `motion.js`:

| Curve | What it is |
|---|---|
| `ease.linear`, `in`, `out`, `inOut`, `expoIn`, `expoOut`, `expoInOut`, `backOut` | ready curves; without a curve `tween` uses `expoOut` and `track` uses `inOut` |
| `bezier(x1, y1, x2, y2)` | the same as `cubic-bezier()` in CSS, with the four numbers from a design tool |
| `steps(count)` | equal jumps, each at the end of its step, the same as `steps()` in CSS |
| `linear('linear(0, 0.8 30%, 1)')` | any curve written as a CSS text, also with missing or double positions |
| `springs.soft`, `snappy`, `bouncy`, `heavy` | named springs, see below |

```js
tween(t, 0.4, 0.6, bezier(0.2, 0, 0, 1));
tween(t, 0.4, springs.snappy.settle, springs.snappy);
```

![Every curve and spring drawn from 0 to 1](../assets/easing-curves.svg)

| Spring | Settles in | Overshoot | Use |
|---|---|---|---|
| `soft` | 1 s | 0% | backgrounds, cards and long text that should not draw attention |
| `snappy` | 0.5 s | 7% | buttons, labels and short words |
| `bouncy` | 1.2 s | 31% | one playful element, such as a sticker or a reaction |
| `heavy` | 1.6 s | 9% | large objects and full-screen headings |

- `settle` is the time in seconds after which a spring stays within 0.1 percent of the way from its end. Another duration plays the same movement faster or slower.
- Named springs start from rest. `spring(t, at)` starts at full speed, as after a hit.
- `linear()` reads the text by the rules of [CSS Easing Functions Level 2](https://www.w3.org/TR/css-easing-2/), read on 2026-12-25. `calc()` is not supported.
- A wrong value stops the film with the name of the function, for example `bezier(): x1 must be a number from 0 to 1, not 25`.
- A live test compares `bezier`, `steps` and `linear` with the same CSS in Chromium. They must agree within 0.001.
- The code is in `motion/runtime/easing.js`. After a change of a curve, draw the picture again with `python scripts/easing_curves.py`. A live test compares the picture with the code.

## `hyperframes` (optional, tested)

Renders films made with [HyperFrames](https://github.com/heygen-com/hyperframes) (HTML and GSAP). `data/film.json` only points to the page:

```json
{ "duration_s": 12, "composition": "work/projects/my-film/film/index.html" }
```

- **Setup:** Node.js 22.19 or newer, then `npm install -g hyperframes@0.10.63`. The kit never installs it for you, and the other engines work without it.
  HyperFrames keeps its own copy of Chrome and downloads it when it is missing. `reels doctor` shows whether the engine is ready.
- **License:** [Apache 2.0](https://github.com/heygen-com/hyperframes/blob/main/LICENSE), which allows this use. Checked on 2026-12-22 for version 0.10.63.
- **Layout:** the root element is 1080 × 1920. HyperFrames draws 4K itself; 720p is scaled down.
- **Encoding:** HyperFrames writes a nearly lossless file, and the kit encodes it with the settings of every other engine.
  The file is always SDR. An HDR clip in the page is converted to SDR by HyperFrames, so the colors around it stay the same.
- **Sound** comes from the `<audio>` elements of the page. A whole film is brought to `audio_lufs`. A preview keeps its own volume, because the rest of the film is unknown.
- **Length:** a composition longer than `duration_s` is cut there. A shorter one gives an error with both lengths.
- `scenes`, `logo`, `audio`, `voice`, `music` and `captions` are not used with a composition, and its page does not get the variables of the brand theme.
- Telemetry and update checks of HyperFrames are turned off during a render. It leaves a `.hyperframes` folder next to the page.
- **Review sheet:** `reels frames` takes all pictures with one `hyperframes snapshot`, which starts the browser once.
  The kit turns off the browser that this command would keep open in the background afterwards.
  The sheet does not compare the length of the composition with `duration_s`. Only the render does.
- The kit cannot block the internet for a composition, because HyperFrames starts its own browser.

The live tests render a short film with it on every system in CI. On your computer they are skipped when HyperFrames is not installed.

## Adding a provider

1. Write the rendering in `src/reelskit/film/<name>.py` and a class in `providers.py` with `name`, `setup`, `available`, `render`, `still` and `stills`.
   Take the encoder settings from `video_arguments` and write the film inside `with replacing(out) as target:`.
2. Add it to `PROVIDERS`.
3. Test at least `available` and the error for a missing program.
4. Describe it here and in a file in `changelog/`.
