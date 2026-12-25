# Instructions for AI agents

Codex, Claude Code and other agents working in this repository read this file.

## Core rules

1. Answer users in their own language, in plain words. Write code, docs, commits and command output in English.
2. **Never publish, send or change other people's data without explicit consent.** This includes social media copy.
3. **Never invent** clients, numbers, reviews or results. Mark missing facts as `[to be completed]`.
4. Run a full render only after the user approves a sheet of key frames.
5. Keep projects, assets, films and previews in `work/`. The folder is private and must never reach the repository.
   The same goes for cookies, tokens and keys.
6. Read tokens only from `REELS_<NAME>_TOKEN`. Never write them into files or commands.

## Where to look

| File | Contents |
|---|---|
| [README.md](README.md) | overview, features, installation, commands |
| [docs/architecture/README.md](docs/architecture/README.md) | architecture index, one file per topic |
| [docs/skills.md](docs/skills.md) | which skill to use and when |
| [.agents/skills/](.agents/skills/) | skill instructions (`SKILL.md`) |
| [docs/architecture/09-store-assets.md](docs/architecture/09-store-assets.md) | layout of `work/` and shared assets |
| [templates/project/](templates/project/) | sample project with a working animation, copied by `reels init` |
| [examples/](examples/README.md) | two finished films to learn from |

## Working with the code

- Python **3.14** in the project `.venv`. Do not lower the version in `pyproject.toml`.
- One change per pull request, with a plain sentence as its title. Never commit to `master`, open a pull request.
- Describe a pull request in four sections: `Type of change`, `What changed`, `Verification`, `Risk and security impact`.
- Before a commit: `ruff check .`, `ruff format --check .`, `mypy` and `reels ci`.
- Code explains itself through names and types. Do not add inline comments. Write a short docstring only when a function does something its signature cannot tell.
- Every numeric production rule lives in `src/reelskit/standards.py` and has a test.
- To read the result of a command, add `--json`: one object with `ok`, `messages` with stable codes, `files` and `data`. See [JSON output](docs/architecture/08-ui-ux.md#json-output).
- New CLI command: a module in `src/reelskit/cli/` with `register()`, added to `COMMAND_GROUPS` in `app.py`.
- New analytics event: add it to `KNOWN_EVENTS` in `src/reelskit/integrations/events.py` and to `docs/architecture/06-analytics-events.md`.
- New provider: a class in `src/reelskit/film/`, an entry in `PROVIDERS` and a section in `docs/architecture/03-providers.md`.
- A skill header needs a `name` equal to its folder. `reels skills list` and the tests check it.
- Add every new file in `docs/architecture/` to the index there.
