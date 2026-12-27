# 12. Python environment

The project requires **Python 3.14**. The core has no external dependencies.

| Item | Value |
|---|---|
| Layout | `src/reelskit`, installed in editable mode |
| Build | hatchling |
| Development tools (`dev` extra) | `ruff>=0.15`, `mypy>=1.19` |
| Animation and sound (`motion` extra) | `numpy`, `scipy`, `playwright` |
| Second [scene detector](02-pipeline.md#scenes-of-your-recordings) (`scenes` extra) | `scenedetect` |
| Lint and format | `ruff check .`, `ruff format --check .` |
| Types | `mypy` in strict mode for `src` and `tests` |
| All checks | `reels ci` |

## Setup (Windows PowerShell)

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev,motion]"
reels ci
```

If `py -3.14` does not work, install Python 3.14, e.g. with `uv python install 3.14`, and use the full path to `python.exe`.

## ffmpeg

Rendering and loudness need `ffmpeg` in PATH. Check it with `ffmpeg -version`. Unit tests do not need it.

## Rules

- Do not lower the Python version in `pyproject.toml` or the workflows.
- Justify every new core dependency in the pull request. Prefer the standard library.
