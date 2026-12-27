# 06. Analytics events

Events are a local log of actions in `work/analytics/events.jsonl` (JSON Lines). Nothing is sent anywhere.

## Record format

```json
{"event": "render_finished", "occurred_at": "2026-12-22T10:00:00+00:00", "project": "summer-in-gdansk", "properties": {"folder": "work/projects/summer-in-gdansk", "provider": "ffmpeg", "fps": 30, "size": "1080p", "quality": "standard", "seconds": 42.5}}
```

| Field | Rule |
|---|---|
| `event` | a name from `KNOWN_EVENTS`, in snake_case |
| `project` | project slug |
| `occurred_at` | UTC, ISO 8601 |
| `properties` | flat pairs with text, a number or a boolean |

## Events

| Event | When | Recorded today |
|---|---|---|
| `render_started` | before the first frame | yes |
| `render_finished` | after a successful render, with its time in `seconds` | yes |
| `render_failed` | after a failed or stopped render, with `seconds` and `reason` | yes |
| `check_passed` | after `reels check` without a problem | yes |
| `check_failed` | after `reels check` with problems, with their number in `problems` | yes |
| `webhook_received` | after a correctly signed webhook | yes |
| `project_created` | after `reels init` | reserved |
| `loudness_measured` | after a loudness measurement | reserved |
| `publish_requested` | when the user asks to publish; the code itself never publishes | reserved |

Every `render_started` is followed by `render_finished` or `render_failed`. A start without an end means that the render is still running or that the whole process was killed.

Events of renders and checks have `folder`, the path of the project from the folder where `reels` runs, so that two projects with the same name are not mixed up.
For a project outside of that folder it is only the name of its own folder. [`reels list`](02-pipeline.md#list-of-projects) reads these events. `reels ci` records no checks.

A preview of a range also records `preview`, `from` and `to`. A render in another [shape](13-render-settings.md#shape) than the one of the project records it as `ratio`.
A render with [other values](02-pipeline.md#parameters) records `with_values`, but not the values, because they can hold a name or a price that is not public yet. A check with other values is not recorded.

`reason` is one of: `stopped by the user`, `missing file`, `no access to a file`, `file error`, `invalid film`, `engine error`, `unexpected error`. The full message appears only in the terminal, because it can hold file paths.

## Privacy

- Keys containing `mail`, `phone`, `token`, `password`, `secret` or `address` are rejected. `ip`, `ipv4` and `ipv6` are rejected as whole words.
- Lists and dictionaries are rejected.
- Records hold no user names or addresses.

## Adding an event

1. Add the name to `KNOWN_EVENTS` in `src/reelskit/integrations/events.py`.
2. Add a row to the table above.
3. Add a test if the event has properties.
