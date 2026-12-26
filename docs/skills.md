# Skills: which one and when

Skills live in `.agents/skills/<name>/SKILL.md`. Codex reads them directly. Claude Code gets copies from `reels skills sync --agent claude-code`.

The skills come with the repository, not with the installed package. `reels skills list`, `reels skills sync` and `reels ci` work in the cloned folder and in any of its subfolders, and outside a clone they say so.

| Stage | Skill | Result |
|---|---|---|
| Idea and goal | [`reel-brief`](../.agents/skills/reel-brief/SKILL.md) | `brief.md` |
| Opening line | [`reel-hook-writer`](../.agents/skills/reel-hook-writer/SKILL.md) | three openings to choose from, the chosen one in `brief.md` |
| Storyboard | [`reel-storyboard`](../.agents/skills/reel-storyboard/SKILL.md) | table of scenes with timing |
| Frame layout | [`reel-safe-margins`](../.agents/skills/reel-safe-margins/SKILL.md) | elements without violations |
| Captions | [`reel-captions`](../.agents/skills/reel-captions/SKILL.md) | word times and caption blocks |
| Loudness | [`reel-loudness`](../.agents/skills/reel-loudness/SKILL.md) | measured LUFS and true peak |
| Promo film | [`reel-promo-film`](../.agents/skills/reel-promo-film/SKILL.md) | the whole process, from brand to MP4 |
| App or website demo | [`reel-product-demo`](../.agents/skills/reel-product-demo/SKILL.md) | film of one task, checked for private data |
| Hook and pace | [`reel-hook-pacing`](../.agents/skills/reel-hook-pacing/SKILL.md) | time grid matched to the beat |
| 2D and 3D animation | [`reel-motion-design`](../.agents/skills/reel-motion-design/SKILL.md) | `film/`, `data/motion.json` |
| Transitions and type | [`reel-transitions-typography`](../.agents/skills/reel-transitions-typography/SKILL.md) | smooth cuts, kinetic text |
| Music and effects | [`reel-sound-design`](../.agents/skills/reel-sound-design/SKILL.md) | `film/score.py`, −14 LUFS |
| Render settings | [`reel-render-settings`](../.agents/skills/reel-render-settings/SKILL.md) | fps, size and quality with a reason |
| Editor's review | [`reel-quality-review`](../.agents/skills/reel-quality-review/SKILL.md) | list of flaws with times and fixes |
| Assets | [`reel-store-assets`](../.agents/skills/reel-store-assets/SKILL.md) | manifest entry with a matching sum |
| CI checks | [`reel-ci-runner`](../.agents/skills/reel-ci-runner/SKILL.md) | `reels ci` result |
| Publishing | [`reel-publish-copy`](../.agents/skills/reel-publish-copy/SKILL.md) | caption and hashtags (draft) |

## Combining skills

1. Follow the dependencies: brief, opening line, hook and pace, storyboard, sound, animation and transitions, layout, captions, render settings, render, review, CI, copy.
2. The user approves each stage before the next one starts.
3. The result of one skill is the input of the next. Do not repeat work.

## Adding a skill

1. Create `.agents/skills/<name>/SKILL.md`.
2. Add a YAML header with a `name` equal to the folder and a `description` that says when to use the skill.
3. Run `reels skills list`, then `reels ci`.
4. Add a row to the table here and update the count in the README.
5. If you use Claude Code, run `reels skills sync --agent claude-code`.
