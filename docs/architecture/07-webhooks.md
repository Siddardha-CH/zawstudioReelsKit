# 07. Webhooks

A webhook is an HTTP message sent after an event. The project has a local receiver that verifies signatures.

## Format

- Method: `POST` with `Content-Type: application/json`.
- Header: `X-Reels-Signature: t=<unix-time>,v1=<hex>`.
- Signature: `HMAC-SHA256(secret, "<t>." + body)` in hex.
- Body: JSON with `type` and `data`.

Allowed types: `project.created`, `render.started`, `render.finished`, `asset.updated`.

## Verification

1. Read `t` and `v1` from the header.
2. Check that `|now - t| <= 300` s, which blocks old requests.
3. Compute the HMAC of `t.` and the raw body, and compare it in constant time with `hmac.compare_digest`.
4. Parse the JSON only after that.
5. Refuse a signature that was used before, so the same request writes only one event.

`verify` does steps 1 to 3. The receiver does all of them.

## Receiver

```powershell
$env:REELS_WEBHOOK_TOKEN = "<random-text-of-16-or-more-characters>"
reels webhook serve --port 8765
```

| Response | Meaning |
|---|---|
| `202` | accepted |
| `400` | invalid JSON, unknown type or invalid `Content-Length` |
| `408` | the whole request did not arrive within 5 s |
| `401` | missing or wrong signature, or a time outside the window |
| `409` | the signature was already used, nothing is written |
| `413` | body larger than 64 KiB |

## Repeated requests

- The receiver remembers the signature of every accepted event until its `t` leaves the 300 s window. After that the same request gets `401`. Refused requests are not remembered.
- **A new event needs a new signature.** `t` counts whole seconds, so two events with the same body in the same second have the same signature, and the second gets `409`. Put something unique in `data`, such as an `id`, or sign with a later `t`.
- **No answer?** Send the same request again within the window. `202` means that it is accepted now, `409` that an earlier try was accepted or is still being written.
- When an event cannot be written, the connection closes without an answer and the signature is free again.
- The memory belongs to one running receiver and is lost when it stops. After a restart, a request that was already accepted is accepted once more while its `t` is inside the window.

## Security

- The receiver binds only to `127.0.0.1`, `localhost` or `::1` (IPv6), chosen with `--host`, and refuses every other address.
- External access needs a TLS proxy outside this repository.
- The secret never reaches the logs. See [05-access-tokens.md](05-access-tokens.md).
- The 5 s limit starts with the connection and covers the request line, the headers and the body together. Sending byte by byte does not extend it. Other requests are answered in the meantime.
- Every answer closes the connection. The receiver first discards for up to 1 s what the sender still sends, so the answer is not lost when it comes before the end of the body, as with `408` and `413`.

## Signing a message in Python

```python
import time

from reelskit.integrations.webhooks import SIGNATURE_HEADER, sign

secret = b"<secret>"
body = b'{"type": "render.finished", "data": {"project": "demo"}}'
headers = {SIGNATURE_HEADER: sign(secret, body, int(time.time()))}
```
