# Contributing

Thank you for helping. This is the shortest path to a good issue or pull request.

## Before you start

1. Check the [existing issues](../../issues) for the same problem.
2. For larger changes, open a **Feature request** and describe the problem before you write code.
3. For a new skill, use the **New skill** template.

## Environment

```sh
python -m venv .venv
python -m pip install -e ".[dev,motion]"
reels ci
```

The tests do not need `ffmpeg`. Type checks and sound tests need the `motion` extra. If you change a render engine, also run the [live tests](docs/architecture/10-ci-runner.md#live-tests), which make real films.

## Code

- The core uses only the standard library. Justify any new dependency in an issue first.
- Everything is in English: names, messages, tests and documentation.
- No inline comments. Prefer clear names, small functions and types. Add a short docstring only where behaviour is not obvious.
- Every numeric rule, such as the 130 px margin, has a test.
- Tests mirror modules: `src/reelskit/integrations/tokens.py` is covered by `tests/test_tokens.py`.
- Keep your own projects and files in `work/`, which git ignores. Never add recordings, cookies or API keys.

## Skills

- Be specific: what to do, in which order, and what to avoid.
- Never invent facts, numbers or results. Link the official documentation of any external service.
- A skill must not publish, send or render a full film without the user's consent.

## Pull requests

1. Name the branch after the change, for example `feat/skill-hook-writer`.
2. Write the title as one clear sentence, for example `Add a margin check for captions`. A pull request is merged as one commit (**Squash and merge**), and this title becomes the name of that commit and the line in the release notes.
3. Fill in all four sections of the template: **Type of change**, **What changed**, **Verification** and **Risk and security impact**. Tick the type and write a short text in the other three.
4. When you change code, describe the change in a new file in [`changelog/`](changelog/README.md), for example `changelog/caption-margin.added.md`. Do not edit `CHANGELOG.md`. A change that users do not notice gets the `skip-changelog` label instead.
5. Make sure CI passes. The **Contribution rules** check explains what is missing in the title, description, commits, authors, files or changelog. Bots cannot be authors or co-authors, except for Dependabot.
6. Keep one change per commit and start the message with its type, for example `feat: add a margin check for captions`:

| Type | Use it for |
|---|---|
| `feat` | a new feature or skill |
| `fix` | a bug fix |
| `docs` | documentation only |
| `chore` | tooling, CI and dependencies |

Nobody commits to `master` directly. Every change goes through a pull request.

## Releases

1. Update `version` in `pyproject.toml` and `src/reelskit/__init__.py`, and run `python scripts/changelog.py 0.3.0`. It moves the entries from `changelog/` to `CHANGELOG.md` under the new version. Without a number it only prints them.
2. Merge the change and push a tag, for example `v0.3.0`. The release stops when changes are still in `changelog/` or under `[Unreleased]`.
3. The `release.yml` workflow tests everything again on every system, then publishes the packages, `zawstudioReelsKit.zip`, and checksums. **What's Changed** in the notes has one line for every merged pull request, with its author and number:

```text
* Add a margin check for captions by @author in #12
```

Pull requests with the `skip-changelog` label are left out.

## Security issues

Do not open a public issue. See [SECURITY.md](SECURITY.md).
