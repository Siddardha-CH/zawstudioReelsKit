# Architecture index

One file per topic. Each one says what the part is, how it works in the code and which rules apply.

| File | Topic | Code in `src/reelskit/` |
|---|---|---|
| [01-overview.md](01-overview.md) | parts of the system and package layout | whole package |
| [02-pipeline.md](02-pipeline.md) | commands, stages and file formats | `cli/`, `project/` |
| [03-providers.md](03-providers.md) | render engines | `film/`, `motion/`, `sound/` |
| [04-agents.md](04-agents.md) | Codex, Claude Code, skill copies | `agents/` |
| [05-access-tokens.md](05-access-tokens.md) | access tokens and redaction | `integrations/tokens.py` |
| [06-analytics-events.md](06-analytics-events.md) | analytics events | `integrations/events.py` |
| [07-webhooks.md](07-webhooks.md) | signatures and the receiver | `integrations/webhooks.py` |
| [08-ui-ux.md](08-ui-ux.md) | terminal output | `cli/console.py`, `progress.py` |
| [09-store-assets.md](09-store-assets.md) | the `work/` folder and asset storage | `project/workspace.py`, `project/assets.py` |
| [10-ci-runner.md](10-ci-runner.md) | local and GitHub checks | `ci.py` |
| [11-security-privacy.md](11-security-privacy.md) | security and privacy | whole package |
| [12-python-environment.md](12-python-environment.md) | Python 3.14 and tooling | `pyproject.toml` |
| [13-render-settings.md](13-render-settings.md) | fps, size and quality recommendations | `delivery/` |

Other documents: [research](../research.md), [skills](../skills.md), [roadmap](../roadmap.md).
