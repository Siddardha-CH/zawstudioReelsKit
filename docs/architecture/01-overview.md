# 01. Overview

The project has four layers, and each can work on its own.

```mermaid
flowchart TB
    subgraph Agents
        Codex[Codex]
        Claude[Claude Code]
    end
    Skills[".agents/skills (source)"]
    Codex --> Skills
    Claude --> Copies[".claude/skills (copy)"]
    Skills -->|reels skills sync| Copies
    CLI["cli"] --> Project["project: config, margins, assets"]
    CLI --> Engines["film and motion: render engines"]
    CLI --> Delivery["delivery: fps, size, quality"]
    Delivery --> Engines
    CLI --> Integrations["integrations: webhooks, events, tokens"]
    CLI --> CI["ci: CI Runner"]
    Engines --> Sound["sound: synthesis, mastering, loudness"]
```

## Layers

| Layer | Purpose | Dependencies |
|---|---|---|
| Skills | instructions for agents | Markdown files only |
| Rules | margins, loudness, format and film specs | standard library |
| Engines | turn a spec into an MP4 | ffmpeg; the `motion` extra for animation |
| Processes | CI, webhooks, events, assets | standard library |

## Principles

1. **No dependencies in the core.** ffmpeg runs as a program and is never imported.
2. **Rules are code.** The 130 px margin, −14 LUFS and the 9:16 layout live in `standards.py`, the other shapes in `delivery/profiles.py`, and all have tests.
3. **A human decides.** Nothing is published or sent without consent.
4. **One source of truth.** Skills in `.agents/skills`, assets in the manifest, rules in `reelskit`.
5. **Data stays local.** There is no telemetry.

## Package layout

```text
src/reelskit/
  standards.py     production rules shared by all modules
  defaults.py      your defaults from reels.toml
  ci.py            CI Runner checks
  doctor.py        checks of the programs a render needs
  progress.py      stage, speed and time left of a render
  cli/             the reels command, one module per command group
  project/         scaffold, configuration, margins, workspace, assets
  delivery/        fps, size and quality: profiles, footage analysis, advice, encoder settings
  film/            data/film.json: spec, validation, ffmpeg render, providers
  motion/          data/motion.json: spec, page server, camera, video clips, render, JS runtime
  sound/           synthesis, mixing, loudness, speech recognition
  agents/          skill discovery and copies
  integrations/    tokens, events, webhooks
```

Specs do not know how they are rendered, and engines do not know about the command line. The `cli` modules only parse arguments, call the domain code and print results.

## Repository layout

```text
.agents/skills/  agent skills
docs/            documentation
examples/        two finished films, one for each main engine
site/            project page
src/             the package
templates/       sample project with a working animation, copied by reels init
tests/           unit tests, one file per module
work/            private projects, assets, films and events, ignored by git
```

Everything outside `work/` is public. [09-store-assets.md](09-store-assets.md) describes `work/`.
