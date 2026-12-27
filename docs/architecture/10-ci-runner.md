# 10. CI Runner

`reels ci` runs the same checks on your computer and in GitHub Actions. The code is in `src/reelskit/ci.py`.

## Checks

| Name | What it verifies | Passes when |
|---|---|---|
| `python` | interpreter version | 3.14 or newer |
| `tests` | `unittest discover -s tests` | exit code 0 |
| `compile` | `compileall` for `src` and `tests` | no syntax errors |
| `skills` | headers in `.agents/skills` | the name matches the folder and a description exists |
| `projects` | the same as `reels check`, for `work/projects/*` and `examples/*` | format, fps, length, margins and the film file follow the rules |
| `assets` | manifest and SHA-256 in `work/assets` and `examples/assets` | no problems |
| `privacy` | `git ls-files work` | nothing from `work/` is tracked |

Every check returns `CheckResult(name, ok, message)`. The command exits with `1` when any check fails.

## Locally

```sh
reels ci
reels ci --skip-tests
```

## GitHub Actions

| Workflow | When | What it does |
|---|---|---|
| `ci.yml` | push to `master`, pull request | `ruff`, `mypy` for three systems, `actionlint` and `zizmor`; unit tests with coverage, `reels ci` and a CLI smoke test on Linux, Windows and macOS; builds the wheel and uses it without optional packages |
| `live-tests.yml` | render code changes, every Monday, by hand | real renders with ffmpeg and Chromium, then checks of the picture, sound, loudness and webhook receiver |
| `installer-e2e.yml` | README, package or template changes, every Monday, by hand | unpacks the release archive on a clean system and runs the commands copied from the README |
| `security.yml` | push to `master`, pull request, every Monday | searches the git history for secrets, checks dependencies for known vulnerabilities, runs CodeQL when the repository is public |
| `review.yml` | pull request | checks the rules from `CONTRIBUTING.md` and keeps one comment with the result |
| `labeler.yml` | pull request | adds labels by branch name and changed files, using `.github/labeler.yml` |
| `retry.yml` | after a failed run | restarts jobs that never got a machine from GitHub, up to three times |
| `release.yml` | tag `v*` | see below |
| `pages.yml` | started by hand | deploys the static page and the [JSON Schema files](02-pipeline.md#help-in-your-editor) of the current version |

`CI passed` is the only check that a branch rule has to require. It fails when any job of `ci.yml` fails.

GitHub reads `labeler.yml`, `retry.yml`, schedules and manual runs from `master` only, so changes to them start working after the merge.

### Live tests

They are in `tests/live_*.py`, and the normal test run does not pick them up. They need ffmpeg and Chromium:

```sh
python -m unittest discover -s tests -p "live_*.py"
```

Set `REELS_LIVE_OUTPUT` to a folder to keep the films. When a live test fails in GitHub Actions, its films are available for three days as an artifact of the run.

Pull requests run them on Linux. Add the `full-ci` label to run them on all three systems.

### Release

A tag starts these steps, and each one has to pass before the next:

1. The tag matches `pyproject.toml`, `src/reelskit/__init__.py` and a section in `CHANGELOG.md`, nothing is left in `changelog/` or under `[Unreleased]`, and its commit is on `master`.
2. CI, the live tests and the installer test pass on every system.
3. The packages, `zawstudioReelsKit.zip` and `SHA256SUMS.txt` are built once and published. `scripts/release_notes.py` writes What's Changed: one line for every pull request merged since the previous release, with its author and number.

In a public repository the files also get a signed proof of origin, which `gh attestation verify` checks. Pull requests that change the release files run the build without publishing.

### Rules for workflows

- Python 3.14 everywhere.
- Workflows can only read the repository. A job that needs more asks for it by name.
- No secrets in workflow files.
- Actions are pinned to a full commit SHA with the version in a comment. Dependabot proposes updates every week, a week after a release at the earliest.
- `pull_request_target` and `workflow_run` never check out or run code from a pull request.

### Cost

GitHub Actions is free for public repositories. In a private one every job is rounded up to a full minute and paid from the monthly allowance, and macOS costs about ten times more per minute than Linux ([prices](https://docs.github.com/en/billing/reference/actions-runner-pricing), checked on 2026-12-22). This is why pull requests run the live tests on Linux only and the installer test only when its files change.

## Adding a check

1. Write a function in `src/reelskit/ci.py` that returns `CheckResult`.
2. Add it to `run()`.
3. Test it in `tests/test_ci.py`.
4. Add a row here.
