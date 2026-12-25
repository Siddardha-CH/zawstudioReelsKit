# 04. Agents

Skills have one source: `.agents/skills/<name>/SKILL.md`.

| Agent | How it reads skills | What you do |
|---|---|---|
| Codex | directly from `.agents/skills/` | nothing |
| Claude Code | copies in `.claude/skills/` | `reels skills sync --agent claude-code` |

## Skill format

```yaml
---
name: reel-brief
description: >-
  Collects the brief before a reel is written. Use at the start of every new project.
---
```

- `name` must equal the folder name, otherwise `reels skills list` reports a problem.
- `description` says when to use the skill, because the agent chooses by it.
- A value can stand on the same line, in quotes, or in a `>` or `|` block below its name.
- The body holds steps, rules and examples, without personal data of clients.

## Copies for Claude Code

A sync makes the copies match the source: skills and files that you removed from `.agents/skills` also disappear from the agent folder. It keeps a list of the files it wrote in `.reels-sync.json` and never changes or deletes anything else there. When you already have your own skill with the same name, the sync stops and tells you.

`TARGETS` in `src/reelskit/agents/sync.py` maps an agent to its folder. The value `None` means the agent reads the source directly.
Copies are in `.gitignore`, so only the source reaches the repository. The command refuses to copy when a skill has a broken header.

## Rules for agents

[AGENTS.md](../../AGENTS.md) holds the full list. The most important ones: no publishing without consent, no invented facts, and the user's own language in conversation.
