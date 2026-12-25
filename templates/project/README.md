# Sample project

A minimal animated film with one title scene. `reels init <slug>` copies `film/` and `data/motion.json` to
`work/projects/<slug>/` and sets `page` in `motion.json` to the new place, so a new project renders at once.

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
