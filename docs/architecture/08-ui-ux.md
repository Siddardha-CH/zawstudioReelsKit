# 08. Terminal UI and UX

The interface is the terminal, because the agent and the human work in the same place. The helpers are in `src/reelskit/cli/console.py`.

## Rules

1. **Text labels:** `[OK]`, `[FAIL]` and `[WARN]`. No emoji, because a Windows console may not show them.
   A warning asks a person to look at something and does not change the exit code.
2. **One message per line.** The result first, then the detail.
3. **An error says what to do.** A missing token names the variable to set.
4. **Failures and warnings go to standard error**, except for summaries such as `reels ci`.
5. **Machine output only where needed.** `reels events` prints JSON Lines.
6. **Exit codes:** `0` success, `1` a check failed, `2` wrong usage or a missing program, `130` stopped with Ctrl+C.
7. **Plain English** without jargon.

## Tables

`console.table(headers, rows)` aligns columns to the widest cell. It counts the columns of a terminal, because a Chinese or Japanese letter and most emoji take two.
Names of folders can hold anything, so `cli/columns.py` replaces control characters with `?` and cuts the middle out of a name that does not fit: `a-very-long-...k-version-2`.

```text
Skill          Description
-------------  ------------------------------------------
reel-brief     Collects the brief before a reel is written
reel-loudness  Measures the loudness of a finished file
```

## Sample output

```text
[OK] configuration and margins are valid
[FAIL] scene 2: right edge at 980 px, maximum is 950 px
```

## Browser

The project page in `site/` is static, without scripts or external fonts. There is no dashboard. Adding one needs a separate decision and a section here.
