# 11. Security and privacy

The project handles footage, client data and tokens. The rule is simple: what does not have to be stored is not stored.

## Threats and protection

| Threat | Protection | Where |
|---|---|---|
| leaked token | environment variables only, redacted messages | `integrations/tokens.py` |
| personal data in events | sensitive keys are rejected | `integrations/events.py` |
| forged webhook | HMAC-SHA256 with constant-time comparison | `integrations/webhooks.py` |
| replayed webhook | 300 s time window, each signature is accepted once until the receiver restarts | `integrations/webhooks.py` |
| oversized body | 64 KiB limit | `integrations/webhooks.py` |
| incomplete or very slow request | 5 s limit for the whole request | `integrations/webhooks.py` |
| receiver exposed to the network | loopback only | `integrations/webhooks.py` |
| path traversal in assets | relative paths without `..` | `project/assets.py` |
| publishing private projects | `work/` is outside git, `privacy` check in `reels ci` | `.gitignore`, `ci.py` |
| committed recordings or secrets | ignored `out/`, `*.mp4`, `*.wav`, `cookies.txt`, `.env` | `.gitignore` |
| unwanted publishing | no publishing code, consent required by the skills | `AGENTS.md` |

## Rules for contributors

- Never commit recordings, films, `cookies.txt`, `.env`, tokens, keys or client data.
- Run `git status` and `reels ci` before a commit.
- Report security problems as described in [SECURITY.md](../../SECURITY.md).

## User privacy

- No telemetry. Events stay on the local disk.
- An agent does not send data to external services without consent.
- Email addresses, phone numbers and client data do not reach the repository or the logs.

## Limits

- A webhook signature does not replace TLS. External access needs a proxy.
- The receiver forgets used signatures when it stops. After a restart, a captured request can be repeated once while its time is still inside the 300 s window.
- Other processes of the same user can read environment variables. Use a secret manager on a shared computer.
- `score.py` and the film page are code. Render only projects you trust.
