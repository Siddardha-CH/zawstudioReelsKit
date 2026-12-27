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
        self,
        spec: FilmSpec,
        root: Path,
        out: Path,
        size: Size,
        quality: Quality,
        span: Span | None = None,
        on_sound: SoundReport | None = None,
    ) -> Path: ...

    def still(self, spec: FilmSpec, root: Path, frame: Span, out: Path, size: Size) -> Path: ...

    def stills(self, spec: FilmSpec, root: Path, frames: list[int], folder: Path) -> list[Path]: ...
```

`setup` tells the user how to install a missing program. `span` is a range of whole frames for `reels render --from --to`. The sound is cut at the same frames as the picture,
and its loudness is set for the whole film first, so a quiet part stays quiet in the preview. `still` saves one frame as PNG for `reels cover`, before any video compression.
`stills` saves many frames for `reels frames`: it gets their numbers, sorted and without duplicates, and returns one PNG of the layout size for each, in the same order.
`on_sound` gets the sound of the film with the tracks it was made of, for [`reels render --stems`](02-pipeline.md#sound-stems). A provider that cannot give them reports an error before it draws.
The tiles and the shaded zones are added by `delivery/sheet.py`, which the `motion` engine uses too.

All engines take their encoder settings from `delivery/encoding.py`: H.264 High, `yuv420p`, CRF and preset from the quality,
a bitrate cap from the size, a keyframe every two seconds with closed GOPs, 48 kHz audio and `+faststart`.
See [13-render-settings.md](13-render-settings.md).

All engines write the film through `replacing(out)` from `delivery/output.py`. It gives them a name in a hidden folder next to `out` and moves that file over `out` only when the render ends well,
so a failed or stopped render keeps the previous film.

A temporary folder always comes from `work_folder()` in `work_folder.py`, never from `tempfile`. It puts a locked marker into the folder,
and by this marker [`reels clean`](02-pipeline.md#cleaning-up) knows what a stopped command left behind and what a running one still needs.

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
- Treatment of clips: one chain in `film/clip_chain.py` for both engines, in the order of the fields of `ClipChain`: frame rate, colors, stabilize, fit.
  The frame rate is first, so every later step works on the frames of the film. A new treatment is a field of its own at its place in this order.
- Space around a clip: `film/clip_fill.py` makes the background of a clip with a `fill`, and `overlay` puts the clip on it, so both leave the chain as one picture of the size of the frame.
  The blur works on a copy with a shorter side of 135 px. It costs little there and looks the same in a 720p and in a 4K film.
- Colors of clips: BT.601 and full range become BT.709. HDR (HLG and PQ) and wide colors such as Display P3 go through `zscale`, and `tonemap=mobius` darkens the highlights of HDR. It leaves everything up to 60% of the white as it is. Its desaturation is off, because ffmpeg 6.1 and 8 do it differently and the same clip would get other colors.
  HLG uses the exact and slower `agamma=0`, because the fast way of `zscale` makes its colors too strong: a green of `#208040` became `#008337`.
  White is 203 cd/m² and the brightest highlight 1000 cd/m², the reference levels of [Report ITU-R BT.2408](https://www.itu.int/pub/R-REP-BT.2408).
  A video without color tags counts as BT.601 up to 576 lines and below 1280 px of width, and as BT.709 above that, the [rule of libplacebo](https://raw.githubusercontent.com/haasn/libplacebo/master/src/colorspace.c).
  When a small test shows that [`libplacebo`](https://ffmpeg.org/ffmpeg-filters.html#libplacebo-1) works, HDR goes through this filter instead (`film/libplacebo.py`).
  It keeps more detail in the highlights, but it needs a full build of ffmpeg and a graphics driver with Vulkan. So the highlights can differ a little between two computers,
  and between two renders on a very busy one, because the test has a time limit of 20 seconds.
  All three sources were checked on 2026-12-25. The kit does not recognize log recordings without tags and Dolby Vision profile 5, so save them with BT.709 colors first.
- Shaky clips: `film/stabilize.py` lets `vidstabdetect` measure the movement of the camera in gray pictures of 540 lines, plans the calm path itself, and `vidstabtransform` only applies it.
  That filter crashes on RGB pictures, which the conversion of HDR gives, so `transform` turns every picture into 8-bit YUV first.
  The path is a Gaussian average over time, with a sigma of 0.7 s at strength 1. The automatic zoom of the filter is not used:
  it covers 99% of the pictures and does not count the rotation ([source of vid.stab 1.1.1](https://github.com/georgmartius/vid.stab/blob/v1.1.1/src/transform.c), checked on 2026-12-25), so a border could stay.
  The kit computes the zoom from the corners of every picture. The one-pass filter `deshake` does not replace a missing vid.stab, because it never zooms and fills empty borders with mirrored pixels.
- Captions: the last layers, one `drawtext` per line with the same time limits and without a fade. The lines stand on a common baseline, so the text does not jump between captions.
  Boxes are filters of their own below all lines of the caption, so a box never covers the letters of the line above it.
- Long films: Windows limits a command to 32,767 characters. A filter graph above 30,000 characters, or 120,000 on other systems, goes to ffmpeg in a file.
  The option for it, [`-/filter_complex`](https://ffmpeg.org/ffmpeg.html#Options), needs ffmpeg 7.0 or newer (checked on 2026-12-25). Shorter graphs also work with older versions.
- Sound: your own track from `audio` and the clips with a `volume` above 0, each measured first and then brought to the [loudness target](02-pipeline.md#loudness-target). A mix gets one gain and a limiter at the end.
  Without any own sound, two sine waves at 110 and 165 Hz.
- Voice with music: `silencedetect` finds the pauses of `voice`, the kit writes a volume curve with one value per millisecond, and `amultiply` applies it to `music`.
  A compressor (`sidechaincompress`) is not used, because its depth changes with the loudness of every word and it reacts only after the voice has started.
  With clips that have sound, the finished mix of both is one track next to the tracks of the clips.
- Several sounds: the used part of every file in `tracks` is cut and measured once. `adelay` moves it to its start, exact to one sample, and `amix` adds the sounds of a role, 32 at a time.
  The kit adds voice, lowered music, effects and clips and brings the sum to the target. The peaks of this mix stay 1 dB lower than those of `audio`, because AAC lifts the sharp peaks of effects.
- Stems: every sound of the mix keeps its own filters and the gain of the mix, so `film/stems.py` can play the sounds of one role again without the others and without the limiter.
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
    page -->|sound cues| score[score.py or built-in effects]
    score --> wav[WAV at the loudness target]
    segments --> mp4[MP4]
    wav --> mp4
```

- A frame depends only on time, so segments are rendered in parallel and in any order.
- `duration` in `motion.json` sets the length. A page with another `duration` gives a warning before the first frame, see [one film length](02-pipeline.md#one-film-length).
- The animation library `motion/runtime/motion.js` is available to the page as `/@reelskit/motion.js`.
- The page knows its [shape](#shape-of-the-page) before it draws anything.
- Its helpers `sequence` and `stagger` place named parts one after another and move a group in turn, see [`data/timeline.json`](02-pipeline.md#datatimelinejson).
- `cue(1.2, 'whoosh')` in the page names a sound and its time, for the built-in effects or for `compose(cues)` in `score.py`, see [sound cues](02-pipeline.md#sound-cues).
- The page gets the colors, fonts, sizes and logos of the [brand theme](09-store-assets.md#brand-theme) as CSS variables such as `--brand-accent`.
- The page gets the [parameters](02-pipeline.md#parameters) of the film as `film.params`, for example `film.params.price`. They are there before its first script runs and stay there after `createFilm`.
  Write a text with `textContent`, because a value can hold any signs, and `innerHTML` and the third argument of `el` read it as HTML.
- `ready` is a promise that the film waits for before the first frame. When it does not finish within 30 s,
  the command stops and lists the requests that are still open. The same limit applies to loading the page.
- `reelskit.sound` provides synthesis, buses, sidechain, a limiter and loudness measurement.
- The browser draws the page at the output size, and still frames skip the inner blur samples.
- A file that the page cannot load stops the render, for example `cannot load missing.png (status 404)`.
  Files needed at the start stop it before the first frame, and files that a later scene asks for stop it at that moment. Only a missing `favicon.ico` is ignored.
- The file server binds to `127.0.0.1` and runs only during a render. It opens only the project, `work/assets/` and the folders in `allow_folders`,
  see [what a film page can read](11-security-privacy.md#what-a-film-page-can-read).
- The page cannot reach the internet or another local server, unless `allow_network` in `motion.json` names the address, see [network access](11-security-privacy.md#network-access-of-a-film-page).
- Ctrl+C ends a render within five seconds: the workers stop, the browsers and `ffmpeg` of the render are closed, and the temporary files are removed. When one worker fails, the others stop too. After a render that was ended by force, run [`reels clean`](02-pipeline.md#cleaning-up).
- It needs `ffmpeg`, `numpy`, `scipy`, `playwright` and Chromium.

### Shape of the page

`window.film` has `width`, `height` and `ratio` from the first line of the page, and `motion.js` exports the same object, so a layout can change with the [shape](13-render-settings.md#shape):

```js
import { createFilm, film } from 'motion';

const columns = film.ratio === '16:9' ? 3 : 1;
const middle = film.height / 2;
```

| Ratio | `film.width` | `film.height` |
|---|---|---|
| `9:16` | 1080 | 1920 |
| `4:5` | 1080 | 1350 |
| `1:1` | 1080 | 1080 |
| `16:9` | 1920 | 1080 |

The window of the browser has the same size, so CSS can do it alone: `width: 100vw`, `height: 100vh`, `top: 50%` or `@media (aspect-ratio: 16/9) { … }`.
The page of `reels init` is written like that and fits all four shapes. A page with `width: 1080px; height: 1920px` shows only its upper part in the other ones.
`reels check <folder> --ratio all --deep` opens the page in every shape and finds text outside the safe area. It prints `[WARN]` for a text that is in the picture of the first shape and in no moment of another.
A page that you open without the kit gets the values of `9:16` from `motion.js`.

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

### Video clips in the film

`clip(parent, file, { at, from, duration, speed, stabilize })` plays a video inside an animated film, for example a phone recording on a tilted card.
A `<video>` element does not work here, because the browser decides on its own when a new picture of it is ready.

```js
import { clip, createFilm, el } from 'motion';

const card = el(document.getElementById('stage'), 'div.card');
const play = clip(card, '../assets/demo.mp4', { at: 1.2, from: 3, duration: 4 });
createFilm({ duration: 6, scenes: [], always: play });
```

| Value | Meaning | Default |
|---|---|---|
| `parent` | element with a set size. The clip fills it like `object-fit: cover`, and CSS for `img.clip` can change that | |
| `file` | path from the folder of the film page, or from the repository root when it starts with `/` | |
| `at` | second of the film at which the clip appears. In a scene that passes `local`, it is counted from the start of the scene | `0` |
| `from` | second of the video file that is shown first | `0` |
| `duration` | how many seconds of the film the clip stays visible | as long as the film asks for it |
| `speed` | `0.5` is slow motion, `2` is twice as fast | `1` |
| `stabilize` | `true` or a strength from 0 to 1 makes a [shaky recording](02-pipeline.md#shaky-recordings) steady | `false` |

Create clips before `createFilm`, and call the returned function in `update` or `always`. It depends only on the time that it gets,
so `play(Math.min(t, 2))` freezes the picture after two seconds.

- **Allowed folders.** The video must be in the project of the film, in `work/assets/` or in a folder named in `allow_folders`,
  like [every other file of the page](11-security-privacy.md#what-a-film-page-can-read).
- **One picture per film frame.** The clip shows the picture that belongs to the start of the film frame, and all motion blur samples of this frame use it.
  The movement of the card is blurred, and two pictures of the video are never mixed.
- **Same frame every time.** Before the first frame the kit asks the page which moments it shows, cuts only those pictures with `ffmpeg`
  and waits until the right one is decoded before each screenshot. The number of workers does not change which picture is shown,
  and `reels cover` and `reels frames` show the same one as the render.
- **Rounding of the browser.** In a box that is not rotated or scaled, films made with different numbers of workers were identical to the byte in the tests.
  In a rotated or scaled box the graphics card can round a few pixels differently by one level of 255, with a clip or without one.
- **Phone recordings.** The rotation, a variable frame rate and HDR (HLG and PQ) are handled in the same chain as [clips in text films](#ffmpeg-ready-tested). HDR becomes standard color with white at 203 cd/m²,
  the HDR Reference White of [Report ITU-R BT.2408-9](https://www.itu.int/pub/R-REP-BT.2408), section 2.1 (checked 2026-12-25), and so do wide colors such as Display P3. This needs an `ffmpeg` with the `zscale` filter.
- **Shaky recordings.** `stabilize` plans the calm path over the whole film, also for a preview, a cover and a review sheet, so they show the same picture as the finished film.
- **Disk.** The pictures are JPEG files of high quality (`-q:v 2`, full color resolution), scaled down until they just cover the film, and never up.
  A very detailed picture of 1080×1920 took 1.9 MB in a test, and 4.7 MB as PNG. So one second at 30 fps needs up to about 60 MB,
  and a landscape clip about three times as much, because the sides outside the film are kept.
  The kit counts one byte per pixel and stops before the cut when the disk has less free space.
- **Cache.** The pictures are in `.cache/clips/` of the project, or next to a page that is in no project, and the kit removes them after the render, after an error and after Ctrl+C.
  Only a process that was killed leaves them behind, and [`reels clean`](02-pipeline.md#cleaning-up) deletes them then. The folder `.cache` is ignored by git.
- **Formats.** MP4, MOV, WebM, MKV, AVI, MPEG-TS, MPEG-PS, FLV, WMV, OGV, MXF, DV and GIF. The content of the file decides, not its name.
  Playlists such as `.m3u8` and `.mpd` are refused, because they make `ffmpeg` open other files, also outside the project and on the network.
- **Clear errors.** A missing or damaged file, a clip that ends before the film stops showing it and a full disk stop the command before the first frame.
  The same happens when `--out` names a clip of the film, so a render never replaces a recording.
- The sound of the clip is not used. Add it to the soundtrack.

**Why not WebCodecs?** [WebCodecs](https://www.w3.org/TR/webcodecs/) could decode the exact frame in the page without files on the disk, for example with [Mediabunny](https://mediabunny.dev/guide/supported-formats-and-codecs).
But browsers do not have to support any codec, and the [Chromium of Playwright](https://playwright.dev/python/docs/browsers) has fewer of them than Google Chrome (checked 2026-12-25).
The kit needs `ffmpeg` anyway, and `ffmpeg` treats codecs, rotation and HDR the same way on every computer and needs no extra library in the page.

### Lottie animations in the film

`lottie(parent, file, { at, speed, loop })` plays an animation in the [Lottie](https://lottie.github.io/) format, for example an icon from a designer.
It is drawn from shapes for every frame, so it stays sharp at 4K, keeps its transparency and gets motion blur.

```js
import { createFilm, el, lottie } from 'motion';

const icon = el(document.getElementById('stage'), 'div.icon');
const play = lottie(icon, '../assets/check.lottie', { at: 1.2, speed: 1.5 });
createFilm({ duration: 6, scenes: [], always: play });
```

| Value | Meaning | Default |
|---|---|---|
| `parent` | element with a set size, one for each animation. The animation fits into it, and CSS for `canvas.lottie` can change that | |
| `file` | `.lottie` or `.json`, as a path from the folder of the film page, or from the repository root when it starts with `/` | |
| `at` | second of the film at which the animation starts. In a scene that passes `local`, it is counted from the start of the scene | `0` |
| `speed` | `0.5` is half as fast, `2` is twice as fast | `1` |
| `loop` | `true` plays it again and again | `false` |

Create the animations before `createFilm`, and call the returned function in `update` or `always`. Before `at` you see the first frame, and after the end the last one.

**The player.** The kit does not contain a Lottie player, and a film page has no internet access. Take two files from the folder `dist`
of the npm package [`@lottiefiles/dotlottie-web`](https://github.com/LottieFiles/dotlottie-web) and put them next to the film page:

```text
film/index.html
film/vendor/dotlottie-web/index.js
film/vendor/dotlottie-web/dotlottie-player.wasm
```

`npm pack @lottiefiles/dotlottie-web` downloads the package as one archive. Its license is [MIT](https://github.com/LottieFiles/dotlottie-web/blob/main/LICENSE) (checked 2026-12-26).
Without these files the render stops and names the folder. The file `dotlottie-player.simd.wasm` is not used, because it draws some pixels in a slightly different way.

- **Speed.** The frame comes from the time of the film and the frame rate in the animation file. So a film with 30 fps and one with 60 fps show the same speed,
  and the samples of motion blur show the moments between two frames.
- **Same frame every time.** The frame does not depend on the frames before it, and the kit waits until the animation is loaded and drawn.
- **Sharp edges.** The animation gets one pixel for each pixel of the film. When `transform: scale()` makes it larger, it becomes soft. So give the element its largest size and scale it down for the smaller moments.
- **Rounding.** A time is rounded to 1/100 of a frame of the animation, because the player skips very small steps.
- **Pictures** must be inside the file. A `.json` that names separate picture files stops the render.
- **Texts** that are not shapes are drawn with a font of the player and not with the font of the design. Convert them to shapes before the export.
- **Clear errors.** A missing or damaged file stops the command before the first frame and is named in the message.
- **Assets.** In `work/assets/` such files have the folder `animations/` and the kind `animation`, which needs a license, see [Shared assets](09-store-assets.md).
  Many free files of LottieFiles have the [Lottie Simple License](https://lottiefiles.com/page/license), which allows commercial use (checked 2026-12-26). Read the terms of each file.
- The sound in a `.lottie` file, its themes and its state machines are not used.

Tested by hand with version 0.85.0: films with one worker and with three were identical to the byte, and the animation was at the same place in films with 30 and 60 fps.

**Why not a video?** A video of the animation has a fixed size, so it is soft at 4K, and an MP4 file with H.264 has no transparency.

### CSS animations in the film

`createFilm` moves the animations of the browser by the film time: `@keyframes` in the style of the page and `element.animate()` in its script.
The browser clock stands still, so a frame is the same in every render, and motion blur works.

```css
@keyframes drop { from { transform: translateY(-200px); opacity: 0; } }
.price { animation: drop 0.6s 0.3s both; }
```

- **Start.** An animation starts together with the scene whose `root` contains its element, here 0.3 s after the start of the scene.
  An element outside every scene starts with the film. Delay, loops, direction, `playbackRate` and fill mode work as in a browser.
- **Later in a scene.** Use `animation-delay`. A class that a script adds in the middle of a scene does not start the animation at that moment,
  because the frames are drawn in any order and nothing remembers when the class came.
- **Own control.** An animation that is already paused when the first frame is drawn stays under the control of the page. Move it in `update` with its `currentTime`.
  Without this pause the film time wins over `currentTime`. An animation that runs and then gets `animation-play-state: paused` stops the command, because nothing remembers the moment of the pause.
  With only moments after the pause, as with `frames --at` or `render --from` there, the command can miss that the animation ran, and then draws its start without a message.
  Do not call `play()` and `pause()` in `update`, because the command cannot notice it and the picture then depends on the number of workers. Move the animation with `currentTime`.
- **Transitions.** A CSS `transition` needs a past, so only its end is shown, and the command gives a warning with the names of the properties.
  Use `tween()` or `@keyframes` for such a movement.
- **Scroll.** A film does not scroll, so an animation with `scroll()` or `view()` as its timeline stops the command with the name of the animation and its element.
- **Note.** `render` and `frames` print the names of the animations that they moved, once for the whole film.
- **Not moved.** Animations inside a shadow root or an iframe and `<animate>` in an SVG stand at their start. An animated GIF does not follow the film time either, use `clip()` for it.
- **Own page.** A page that sets `window.film` without `createFilm` moves its animations itself, with `animation.pause()` and `animation.currentTime`.
- **Ready.** The clock also stands still while the page loads. So a `ready` that waits for `animation.finished` stops the command, and one that waits for `animation.ready` works.
- **Speed.** A page without such animations is drawn as fast as before. With 400 letters that move at the same time, one picture took 63 ms instead of 52 ms in a test.

## `hyperframes` (optional, tested)

Renders films made with [HyperFrames](https://github.com/heygen-com/hyperframes) (HTML and GSAP). `data/film.json` only points to the page:

```json
{ "duration_s": 12, "composition": "work/projects/my-film/film/index.html" }
```

- **Setup:** Node.js 22.19 or newer, then `npm install -g hyperframes@0.10.63`. The kit never installs it for you, and the other engines work without it.
  HyperFrames keeps its own copy of Chrome and downloads it when it is missing. `reels doctor` shows whether the engine is ready.
- **License:** [Apache 2.0](https://github.com/heygen-com/hyperframes/blob/main/LICENSE), which allows this use. Checked on 2026-12-22 for version 0.10.63.
- **Layout:** the root element is 1080 × 1920, or the `size` in `film.json` for a page of another [shape](13-render-settings.md#shape). HyperFrames draws 4K itself; 720p is scaled down.
  The kit passes its presets `portrait`, `square` and `landscape`, and `-4k` for 4K ([commands](https://hyperframes.heygen.com/packages/cli),
  [4K](https://hyperframes.heygen.com/guides/4k-rendering.md), checked on 2026-12-25). There is no preset for 4:5, so such a page is always drawn at 1080 × 1350 and scaled.
- **Encoding:** HyperFrames writes a nearly lossless file, and the kit encodes it with the settings of every other engine.
  The file is always SDR. An HDR clip in the page is converted to SDR by HyperFrames, so the colors around it stay the same.
- **Sound** comes from the `<audio>` elements of the page. A whole film is brought to the loudness target. A preview keeps its own volume, because the rest of the film is unknown.
- **Length:** a composition longer than `duration_s` is cut there. A shorter one gives an error with both lengths.
- **Progress** counts the captured frames, but it has no time left: HyperFrames encodes the frames afterwards, and that can take longer than the capture.
- `scenes`, `logo`, `audio`, `voice`, `music`, `tracks` and `captions` are not used with a composition, and its page does not get the variables of the brand theme.
- Telemetry and update checks of HyperFrames are turned off during a render. It leaves a `.hyperframes` folder next to the page.
- **Review sheet:** `reels frames` takes all pictures with one `hyperframes snapshot`, which starts the browser once.
  The kit turns off the browser that this command would keep open in the background afterwards.
  The sheet does not compare the length of the composition with `duration_s`. Only the render does.
- The kit cannot block the internet for a composition, because HyperFrames starts its own browser.

The live tests render a short film with it on every system in CI. On your computer they are skipped when HyperFrames is not installed.

## Adding a provider

1. Write the rendering in `src/reelskit/film/<name>.py` and a class in `providers.py` with `name`, `setup`, `available`, `render`, `still` and `stills`.
   Take the encoder settings from `video_arguments` and write the film inside `with replacing(out) as target:`.
   Name each stage with `progress.start("frames", number_of_frames)` and count with `progress.advance()`, or let `progress.read_frames()` read the frame numbers from the output of a program.
2. Add it to `PROVIDERS`.
3. Test at least `available` and the error for a missing program.
4. Describe it here and in a file in `changelog/`.
