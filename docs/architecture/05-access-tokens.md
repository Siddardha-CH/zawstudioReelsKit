# 05. Access tokens

A token is a secret that allows an action in a service, such as signing a webhook. The code never stores it.

## Rules

1. **Only from the environment:** `REELS_<NAME>_TOKEN`, e.g. `REELS_WEBHOOK_TOKEN`.
2. **Never in files:** not in `reel.json`, `film.json`, `reels.toml`, the README, logs or the repository.
3. **At least 16 characters.** Shorter values are rejected.
4. **Redaction:** `redact(text, tokens)` replaces the value with `<name:hidden>`. Use it before printing any text that may contain a token.
5. **No value in `repr`:** `Token(name='webhook')`.
6. **Messages** show the variable name, never the value.

## Example (Windows PowerShell, for one session)

```powershell
$env:REELS_WEBHOOK_TOKEN = "<random-text-of-16-or-more-characters>"
reels webhook serve
```

Without the variable:

```text
[FAIL] missing token. Set the environment variable REELS_WEBHOOK_TOKEN. Never store tokens in files.
```

## Rotation

Change the value in the environment and restart the service. Signatures made with the old value stop working at once.

## What to avoid

- Pasting a token into a chat or a pull request.
- Passing it as a command argument, because it stays in the shell history.
- Writing it to `work/analytics/`. Events reject the keys `token` and `secret`.
