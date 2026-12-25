# Sample project

A minimal animated film with one title scene. `reels init <slug>` copies `film/` and `data/motion.json` to
`work/projects/<slug>/` and sets `page` in `motion.json` to the new place, so a new project renders at once.

The film lasts 4 seconds. To change that, set the same length in `duration_s` of `data/reel.json`, `duration` of `data/motion.json`
and `DURATION` in `film/film.js`. The render uses `motion.json` and warns when the others differ.

| Folder | Contents |
|---|---|
| `data/` | configuration: `reel.json` and `motion.json` |
| `film/` | film page: scenes, animation, styles |

A project created with `reels init` also has `assets/` for its own images, `video/` for source footage and `out/` for renders.

```sh
reels frames templates/project --out work/preview.png
reels init <slug>
reels render work/projects/<slug>
reels check work/projects/<slug>
```
