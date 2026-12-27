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
| film page that loads or sends something over the internet | blocked unless `motion.json` allows the address | `motion/network.py` |
| film page that reads private files | only its project, `work/assets/` and the folders in `allow_folders` are open | `motion/access.py` |
| path traversal in assets | relative paths without `..` | `project/assets.py` |
| publishing private projects | `work/` is outside git, `privacy` check in `reels ci` | `.gitignore`, `ci.py` |
| review page that sends or loads something | no address in the page, a Content Security Policy that allows only its own script and style by hash | `delivery/review_page.py` |
| commands for an agent or a terminal hidden in the notes of a client | size and type limits, control and invisible characters removed, every line printed as a quote, also when it is longer than the terminal | `project/notes.py` |
| voice recording that leaves the computer | the speech model runs on this computer, only the model itself is downloaded, and only after a yes; no sign-in and no usage data are sent | `sound/speech_model.py` |
| changed speech model | a name stands for one fixed commit of the published files | `sound/speech_model.py` |
| committed recordings or secrets | ignored `out/`, `*.mp4`, `*.wav`, `cookies.txt`, `.env` | `.gitignore` |
| unwanted publishing | no publishing code, consent required by the skills | `AGENTS.md` |

## Network access of a film page

A page of the `motion` engine can reach only the files of the film. When it asks for any other address, `reels render`, `reels frames`, `reels cover` and `reels check --deep` stop and name the address and the fix:

```text
[FAIL] the film page did not start: blocked https://fonts.example/inter.woff2 (download it to work/assets/fonts and run reels assets scan). Or allow it in motion.json with "allow_network": ["https://fonts.example"]
```

A film that uses the internet can look different tomorrow, and its page can send out what it reads. When you still need an address, allow it in `data/motion.json`:

```json
{ "page": "work/projects/my-film/film/index.html", "duration": 12, "allow_network": ["https://example.com"] }
```

- An entry is a scheme and a host, and a port when it is not the usual one. It opens only that host and port, also for WebSocket. A path or a wildcard is refused.
- `reels check` and every render, review sheet and cover name the allowed addresses in a `[WARN]` line.
- A redirect from an allowed address to another one is blocked. So is another program on your computer, because `127.0.0.1` with a different port is outside the film.
- The browser reaches an allowed address directly, not through the proxy of your system.

The browser itself keeps the rule. It starts with a proxy that refuses every request, and only the film and the allowed addresses go around it ([bypass rules](https://chromium.googlesource.com/chromium/src/+/HEAD/net/docs/proxy.md), checked on 2026-12-25).
It does not look up other names, and WebRTC cannot use UDP. The block therefore holds for scripts, fonts, images, `fetch`, WebSocket, workers, frames and popups, and the files of the film take no detour.

Two things are not covered:

- `score.py` is a normal Python program and can use the network.
- [HyperFrames](03-providers.md#hyperframes-optional-tested) starts its own browser and downloads online media itself. Version 0.10.63 has no option to turn this off, so keep the files of such a film in the project.

## What a film page can read

A page of the `motion` engine can come from somebody else, for example as a template. During a render the file server gives it only:

- **its project:** the nearest folder above the page that has `data/motion.json`,
- **`work/assets/`**, the files shared by all films,
- **the folders in `allow_folders`** of `motion.json`, as paths from the folder where you run `reels`,
- **the animation library** at `/@reelskit/`.

```json
{ "page": "work/projects/my-film/film/index.html", "duration": 12, "allow_folders": ["work/brand/fonts"] }
```

Every other address gets the status 403, whether a file is there or not. The render stops and says what to do:

```text
[FAIL] the film page did not start: cannot load work/brand/logo.svg (status 403): it is outside the project and work/assets/, so copy it there or name its folder in allow_folders of motion.json
```

- **Links** are followed before the check, so a link inside the project cannot open a file outside of it. The project and `work/assets/` can be links themselves.
- **Names that start with a dot** stay closed in every folder, for example `.env` and `.git`. Only `.cache` is open, the folder reserved for files that the kit makes for the page.
- **Paths** with `..` are refused, and on Windows also a backslash, a drive, `file::$DATA`, a dot or a space at the end of a name and names such as `NUL`.
- **Folders** are never listed. The address of a folder gets 404, so a page asks for `intro/index.html` and not for `intro/`.
- **The video of `clip()`** follows the same rules, although ffmpeg opens it and not the browser. A playlist such as `.m3u8` is refused, also under another name, because it can name any file.
- **Every sound, film and picture** that ffmpeg opens for a command follows that rule too, for example in `reels loudness`, `reels beats` and `reels assets report`.
- **`allow_folders`** cannot open the main folder, `work` or `work/projects` as a whole, or a folder that is reached through a link to the outside. `reels check` reports such an entry.
  `reels check` and every render, review sheet and cover name them before the first frame: `The film page may also read: work/brand/fonts`.

Read `allow_folders` and `allow_network` before you render a project from somebody else, because its author wrote these lists too. The page can send what it reads to every address in `allow_network`.
HyperFrames compositions are served by HyperFrames, so these rules do not apply to them.

## Rules for contributors

- Never commit recordings, films, `cookies.txt`, `.env`, tokens, keys or client data.
- Run `git status` and `reels ci` before a commit.
- Report security problems as described in [SECURITY.md](../../SECURITY.md).

## User privacy

- No telemetry. Events stay on the local disk.
- An agent does not send data to external services without consent.
- `reels captions --from-audio` hears a recording on this computer. The only connection it can make is the download of a speech model, after a question.
- Email addresses, phone numbers and client data do not reach the repository or the logs.

## Limits

- A webhook signature does not replace TLS. External access needs a proxy.
- The receiver forgets used signatures when it stops. After a restart, a captured request can be repeated once while its time is still inside the 300 s window.
- Other processes of the same user can read environment variables. Use a secret manager on a shared computer.
- `score.py` is Python code and can read every file of yours. Render only projects you trust.
