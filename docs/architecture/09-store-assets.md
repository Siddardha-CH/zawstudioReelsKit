# 09. The work folder and asset storage

Everything private lives in `work/`. Git ignores the whole folder and `reels init` creates it.

## Layout

```text
work/
  projects/<slug>/     one reel
    brief.md           goal and decisions
    data/              reel.json, motion.json
    film/              scenes, animation, music
    assets/            images used only by this reel
    video/             source footage
    out/               finished films and previews
  assets/              files shared by all reels
    manifest.json      list with licenses and sums
    brand/ fonts/ music/ photos/ video/ copy/
  analytics/           events.jsonl
```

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
| `kind` | `brand`, `font`, `music`, `photo`, `video` or `copy` |
| `path` | relative, without `..` or a drive |
| `sha256` | sum of the file, compared on every check |
| `license` | required for `font`, `music`, `photo` and `video` |
| `source` | where the file comes from |

## Adding a file

1. Put the file in the folder of its kind.
2. Run `reels assets scan` to build the entries with their sums. It reads only the six folders above. A file anywhere
   else, such as `pictures/a.png` or `loose.png`, gets no entry, and a `[WARN]` line says where to move it.
3. Fill in `license` and `source`.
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

## Protection

- Absolute paths, drives and `..` are rejected by `safe_relative_path`.
- A changed file shows up as a SHA-256 mismatch.
- `reels ci` fails when anything from `work/` is tracked by git.
- Git does not back up `work/`. Make your own backup.

## Licenses

- Fonts: prefer the OFL. System fonts such as Arial and Calibri have a Microsoft license and must not reach the repository.
- Music and photos: you need the right to publish on the platforms. "Free to download" is not enough.
- Client material: only with the client's consent and without personal data in the manifest.
