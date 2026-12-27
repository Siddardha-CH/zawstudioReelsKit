# 09. The work folder and asset storage

Everything private lives in `work/`. Git ignores the whole folder and `reels init` creates it.

## Layout

```text
work/
  projects/<slug>/     one reel
    brief.md           goal and decisions
    data/              reel.json, motion.json, cuts.json
    film/              scenes, animation, music
    assets/            images used only by this reel
    assets/sfx/kit/    built-in sound effects with their own manifest.json
    video/             source footage and the clip from reels cut
    out/               finished films, their versions and previews
    .cache/            pictures of video clips, only during a render
  assets/              files shared by all reels
    manifest.json      list with licenses and sums
    animations/ brand/ fonts/ music/ photos/ video/ copy/
    brand/theme.json   colors, fonts, sizes and logos of the brand
  analytics/           events.jsonl
  .cache/stabilize/    measured movement of shaky clips, can be deleted at any time
```

`output` in [`reels.toml`](13-render-settings.md#your-own-defaults) puts the finished films of all projects into another folder instead of `out/`.

All paths are defined in `src/reelskit/project/workspace.py`. A film page links files from the repository root,
e.g. `/work/assets/fonts/brand.ttf`. It can read its own project and `work/assets/`. Any other folder needs its name in `allow_folders` of `motion.json`,
see [what a film page can read](11-security-privacy.md#what-a-film-page-can-read).

`reels init <slug> --projects-root <folder>` creates a project in another folder. The motion engine reads only files inside the folder
where `reels` runs, so for a folder outside of it the message after `init` names the folder to open the terminal in.

## Manifest

```json
{
  "version": 1,
  "assets": [
    {
      "id": "font-ofl-sans",
      "kind": "font",
      "path": "fonts/ofl-sans.ttf",
      "sha256": "<64 hex characters>",
      "license": "SIL Open Font License 1.1",
      "source": "https://fonts.google.com/...",
      "tags": ["captions"]
    }
  ]
}
```

| Field | Rule |
|---|---|
| `id` | unique; `scan` adds the file type or a number when two files share a name, and never changes an id you already have, also when the file moves |
| `kind` | `animation`, `brand`, `font`, `music`, `photo`, `video` or `copy` |
| `path` | relative, without `..` or a drive |
| `sha256` | sum of the file, compared on every check |
| `license` | required for `animation`, `font`, `music`, `photo` and `video` |
| `source` | where the file comes from |
| `author` | optional, but `reels credits` needs it for a license such as CC BY |
| `title` | optional; without it `reels credits` uses the file name |

## Adding a file

1. Put the file in the folder of its kind.
2. Run `reels assets scan` to build the entries with their sums. It reads only the seven folders above. A file anywhere
   else, such as `pictures/a.png` or `loose.png`, gets no entry, and a `[WARN]` line says where to move it.
3. Fill in `license` and `source`, and add `author` when the license asks for a credit.
4. Run `reels assets verify` or `reels ci`.

## Renaming, replacing and deleting files

`reels assets scan` recognizes a file by its content first and by its path second. It prints every change of an old entry.

| What you did | What happens to the entry |
|---|---|
| renamed or moved a file | keeps its id, license, source and tags; `moved: music/song.mp3 -> music/theme.mp3` |
| moved it to the folder of another kind | the same, and `kind` follows the folder |
| copied a file | stays with the original; the copy gets a new, empty entry |
| renamed a file and put another one at the old path | goes to the new name; the other file gets a new, empty entry |
| changed a file at the same path | stays, with a new sum |
| deleted a file | a license, source or tags: stays, with a `[WARN]`; none of them: `removed: photos/old.png` |
| replaced a file with another one from the manifest | removed, with a `[WARN]` that prints its license, source and tags |

An entry that you filled in stays because the file can be somewhere else: files are often not copied to another computer together with the manifest.
`reels ci` accepts such an entry, and `reels assets verify` reports the missing file until you put it back or delete the entry.

## Brand theme

`work/assets/brand/theme.json` holds the look of the brand: colors, fonts, sizes, the radius of corners, logo files and the speed of motion.
Every project in the folder where `reels` runs reads it, so one change there changes all films. A film that uses no name of the brand does not need the file.

```json
{
  "color": {
    "$type": "color",
    "accent": { "$value": "#FF3B30" },
    "paper": { "$value": { "colorSpace": "srgb", "components": [0.953, 0.918, 0.843] } },
    "title": { "$value": "{color.accent}" }
  },
  "font": {
    "title": {
      "$type": "fontFamily",
      "$value": ["Archivo Black", "sans-serif"],
      "$extensions": { "dev.zawstudio.reelskit": { "file": "work/assets/fonts/ArchivoBlack-Regular.ttf" } }
    }
  },
  "size": {
    "$type": "dimension",
    "title": { "$value": { "value": 120, "unit": "px" } },
    "radius": { "$value": { "value": 24, "unit": "px" } }
  },
  "motion": { "enter": { "$type": "duration", "$value": { "value": 300, "unit": "ms" } } },
  "logo": { "$extensions": { "dev.zawstudio.reelskit": { "file": "work/assets/brand/logo.png" } } }
}
```

The file has the [Design Tokens format, version 2025.10](https://www.designtokens.org/tr/2025.10/) (read on 2026-12-25), so a design tool can export it.
`reels theme import <file>` checks an export, shows every value with its names and saves the file as the theme. It replaces another theme only with `--replace`.

The format has no type for files. The path of a font or a logo is therefore in `$extensions`, relative to the folder where `reels` runs.
A path in `$value` with the type `file` is refused, and the message shows the right form.
A design tool does not know this path, so the import names each font without a file, and you add the path by hand. Keep it when you import a new export.
Keep these files in `work/assets/`. A film page cannot read them from another folder that is not in its `allow_folders`.

### Names in a film

| Token | In `film.json` | In a film page of the motion engine |
|---|---|---|
| `color.accent` | `"color": "brand.accent"` | `var(--brand-accent)` |
| `font.title` | `"font": "brand.title"` | `font-family: var(--brand-font-title)` |
| `size.title`, a dimension or a number | `"size": "brand.title"` | `font-size: var(--brand-size-title)` |
| `size.radius` | | `border-radius: var(--brand-size-radius)` |
| `motion.enter` | `"fade_s": "brand.enter"` | `var(--brand-motion-enter)`, here `0.3s` |
| `logo` | `"logo": "brand.logo"` | `background: var(--brand-logo) center / contain no-repeat` |

- **In `film.json`** a name is `brand.` and the full name of the token, such as `brand.color.accent`. The first group can be left out when only one token
  of the type that fits the field has the rest of the name, so `brand.title` is a color in `color` and a font in `font`.
  Names work in `background`, `font`, `logo` and `fade_s`, and in every `color` and `size` that takes one value.
  The [space around a clip](02-pipeline.md#space-around-a-wide-clip) takes colors of the theme on its own.
- **An unknown name** stops the film, and the message has the closest name. The path of a file that exists, such as `brand.ttf`, stays a path.
- **A size** in `film.json` is a whole number, so `6.4rem` (102.4 px) becomes 102 there. A film page gets `102.4px`.
- **In a film page** a variable is `--brand-` and the full name with hyphens instead of dots and spaces. A color also has the short form
  when no other token has that variable: next to the logo above, a color `color.logo` is only `--brand-color-logo`. The import shows the variable of each token.
  When two full names become one variable, such as `color.a b` and `color.a-b`, the import and `reels check` print a `[WARN]`.
  The variables are there before the page runs. A page can replace one with its own rule, such as `:root { --brand-accent: #00C853; }`.
- **Fonts** need no `@font-face` in the page, because the variable of a font already loads its file. Use a TTF or OTF file, which both engines read.
- **In JavaScript** read a value with `getComputedStyle(document.documentElement).getPropertyValue("--brand-motion-enter")`. `parseFloat` turns it into pixels or seconds.
- Only `reels` sets the variables. For a page that you also open by hand, write a second value: `var(--brand-accent, #FF3B30)`.
  A HyperFrames composition does not get them.

### What is read

| Type | Value | Older drafts |
|---|---|---|
| `color` | `srgb` with `alpha`, or another color space with `hex` | `"#FF3B30"`, also with 3, 4 or 8 digits |
| `dimension` | `px` or `rem`, 1 rem is 16 px | `"16px"`, `"1.5rem"` |
| `duration` | `ms` or `s` | `"300ms"` |
| `fontFamily` | one name or a list | |
| `number` | a number | |

Groups, a `$type` of a group, `$root` and aliases such as `{color.accent}` work. Aliases that form a loop give an error with their names.
Other types, such as `shadow` or `typography`, and `$extends` or `$ref` are left out with a `[WARN]` during the import.
When nothing else is in the file, the import stops and names them. Resolver files are not supported.
A mistake in the theme stops `reels check` and every render with `[FAIL] theme.json: ...`.
`reels assets scan` leaves out `theme.json`, so you can edit it at any time.

### Colors that are almost right

With a theme `reels check` reads the hex colors in `film.json` and in the CSS, HTML and JavaScript files of the project. It prints `[WARN]` for a color that is close
to a color of the brand but not equal, for example `#FF3A30 is almost the brand color #FF3B30 (brand.accent), use that color`.
The difference is measured in [OKLab](https://bottosson.github.io/posts/oklab/), where equal distances look equally large. The limit is 0.02, the smallest
difference that people notice according to [CSS Color 4](https://www.w3.org/TR/css-color-4/) (read on 2026-12-25). Next to black this distance is large even
for one step, so a color is also close when red, green and blue each differ by at most 3 of 255, such as `#010101` and `#000000`.
Transparency does not count, and colors written as `rgb()` or by name are not read.

The check also warns about a missing font or logo file, and about a `--brand-` variable without a value, because CSS ignores such a rule without an error.
This works without `theme.json` too, for example in a project that was copied without it. A variable that the page sets itself or uses with a second value
gives no warning. The check reads only the files of the project, not a stylesheet from another folder.

## Credits of a film

`reels credits work/projects/<slug>` lists the pictures, animations, videos, sounds and fonts that the film really uses, with their licenses from the manifest.
It prints one line for the post and a list of all files, and `--out work/projects/<slug>/out/credits.txt` also saves them.

```text
Text for the post:
Music: "Morning" by Jan Kowalski (https://example.org/morning), licensed under CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/)

All files in the film:
1. "Morning" (music)
   Author: Jan Kowalski
   Source: https://example.org/morning
   License: CC BY 4.0, https://creativecommons.org/licenses/by/4.0/
```

The line names the title, author, source and license, as Creative Commons
[recommends](https://wiki.creativecommons.org/wiki/Recommended_practices_for_attribution) (checked 2026-12-25).
**The command helps you and is not legal advice.** Read the license of every file before you publish.

The command knows the licenses below in their common spellings, for example `CC BY 4.0`, `CC-BY-4.0` or the address of the license.

| License | Author needed | Commercial use | Changes | The command |
|---|---|---|---|---|
| [CC BY](https://creativecommons.org/licenses/by/4.0/) | yes | yes | yes | writes the credit |
| [CC BY-SA](https://creativecommons.org/licenses/by-sa/4.0/) | yes | yes | under the same license | writes the credit and warns |
| [CC BY-NC](https://creativecommons.org/licenses/by-nc/4.0/) | yes | no | yes | writes the credit and warns |
| [CC BY-NC-SA](https://creativecommons.org/licenses/by-nc-sa/4.0/) | yes | no | under the same license | writes the credit and warns |
| [CC BY-ND](https://creativecommons.org/licenses/by-nd/4.0/) | yes | yes | no | writes the credit and warns |
| [CC BY-NC-ND](https://creativecommons.org/licenses/by-nc-nd/4.0/) | yes | no | no | writes the credit and warns |
| [CC0](https://creativecommons.org/publicdomain/zero/1.0/), [public domain](https://creativecommons.org/publicdomain/mark/1.0/) | no | yes | yes | lists the file |
| [SIL Open Font License](https://openfontlicense.org/ofl-faq/) in a film | no | yes | yes | lists the file |
| `own work` | no | yes | yes | lists the file |
| `MIT (ZAWStudio Reels Kit)`, written by [`reels sfx add`](02-pipeline.md#built-in-sound-effects) | no | yes | yes | lists the file |
| any other text | not known | not known | not known | lists the file and asks you to read the license; names it in the post when `author` is filled in |

- **NonCommercial (NC)** always gives a warning, because the project files do not say whether a film is commercial.
- **NoDerivatives (ND) and ShareAlike (SA)** matter for music in every film: Creative Commons
  [says](https://creativecommons.org/faq/) that music in timed relation with a moving image is always an adaptation, so a changed version (checked 2026-12-25).
- **No license or a missing author** stops the command with exit code 1. The message names the file and the field to fill in. `unknown` counts as no license.
- **Files without an entry**, such as pictures in the project folder, stop the command too. When you made them all, add `--own`. Move the files of other people to `work/assets` and scan them.
- **A file replaced under the same name**, for example new music, gives a `[WARN]`: the manifest still describes the old file, so the credit may belong to another one. Correct the entry first and then scan, because a scan saves the new SHA-256 and keeps the license and the author.
- `brand` and `copy` files need no license and count as your own work.

The command reads `motion.json` or `film.json` and, for an animated film, the page with its styles, scripts, data files and `score.py`.
It also finds the files that an SVG drawing names, and the fonts and logos behind names from the [brand theme](#brand-theme), such as `brand.title` and `--brand-font-title`.
It looks for the names in a data file from the folder of the repository, of the data file and of the page. Names in comments do not count.
It cannot see a name that the code builds while it runs, and it does not open addresses on the internet. It prints a `[WARN]` when it notices such a name, and you add that credit by hand.
When it cannot decide, it names a file too many and never leaves one out silently. A comment that holds an odd quote, as in `27"`, or a tag such as `<img>` can therefore count, and a text on the screen that ends with `.mp4` gives a `[WARN]`.
Run it in the folder that holds `work/`, like `reels render`: when it finds none of the files that the film names, it stops with exit code 2.
Creative Commons also asks you to say when you changed the work, for example `cropped from the original`. The command cannot know this, so add it yourself.

## Finding duplicate and unused files

`reels assets report` lists files that take space for nothing. It only reads files and deletes nothing.
You decide what to delete, because a film that is packed, in another folder or on another computer can still use a file.

| List | What is in it |
|---|---|
| Equal files | files with the same SHA-256 sum, with the projects that use each one |
| Pictures that look the same | the same picture in another size or format, also a transparent logo and its copy on a white or black background. Compare them yourself |
| Maybe used | files of which only the name, a part of it or the folder is written somewhere, so code can build the path, e.g. `` `photos/day-${number}.jpg` ``, and files that only an [earlier version of a film](02-pipeline.md#earlier-versions-of-a-film) or another file in `out/` names |
| Not used | files that nothing names, the largest first, with their total size. Look at a file before you delete it |

Each list shows 20 lines, `--all` shows everything. The report covers `work/assets/` and the `assets/` folder of every project.
Texts, licenses, code and data are not listed, such as `.txt`, `.md`, `.pdf`, `.srt`, `.css`, `.js` and `.json`. Hidden files and `node_modules` are skipped.

A file counts as used when a text file in `work/` or `examples/` holds its path. These types are searched:

- pages, style sheets and drawings: `.html`, `.htm`, `.xhtml`, `.css`, `.svg`, `.gltf`
- scripts: `.js`, `.mjs`, `.cjs`, `.py`, `.sh`, `.ps1`, `.bat`, `.cmd`
- data: `.json`, `.csv`, `.tsv`, `.txt`, `.xml`, `.yaml`, `.yml`, `.toml`

The path can count from the repository root, from the file itself or from the film page of the project. `%20`, `?v=1`, `\` and capital letters make no difference.
For projects in another folder add `--projects-root <folder>`, the same option as in `reels init`.

- A name in a comment counts as use. A name in `brief.md`, in the manifest of the assets or in a `.txt` file next to them does not.
- The fonts and logos that the [brand theme](#brand-theme) names count as used, even when no film uses them.
- A folder counts with a slash, such as `photos/` or `ASSETS / "photos"`, in a call that joins a path, such as `os.path.join(ASSETS, "photos", name)`,
  and next to its parent folder, such as `"assets", "photos"`. The folder `work/assets/` alone says nothing about a single file.
- These files look unused, although code can use them: a name without its ending when no folder is written (`` `${name}.jpg` ``),
  a folder that is written as a single word (`folder = "photos"`), a name that code changes (`"day-NN.jpg".replace("NN", number)`)
  and a name that is written only in a type that is not searched, such as `.ts`.
- A `[WARN]` names each file that is not saved as UTF-8, because special letters in it cannot be read.
- Links to other folders are not followed. A `[WARN]` names each one, because assets that are used only behind it look unused.
- SVG and HEIC pictures, animations, videos, music and fonts are compared only by their sum. ffmpeg cannot read some pictures, such as an animated WebP, and a `[WARN]` names them.
- Without ffmpeg the report works, but it has no list of pictures that look the same.

Two pictures look the same when they share 90 % of their edges (`SIMILAR_PICTURE_SHARE` in `standards.py`) in a small copy of 17 x 17 pixels.
A cropped picture and a picture that is almost empty are not found, and two shades of one color or two screens of one app can look the same.

## Protection

- Absolute paths, drives and `..` are rejected by `safe_relative_path`.
- A changed file shows up as a SHA-256 mismatch.
- `reels ci` fails when anything from `work/` is tracked by git.
- Git does not back up `work/`. Make your own backup.

## Licenses

- Fonts: prefer the OFL. System fonts such as Arial and Calibri have a Microsoft license and must not reach the repository.
- Animations: a free Lottie file has terms too, so save its license and its page before you use it.
- Music and photos: you need the right to publish on the platforms. "Free to download" is not enough.
- Client material: only with the client's consent and without personal data in the manifest.
