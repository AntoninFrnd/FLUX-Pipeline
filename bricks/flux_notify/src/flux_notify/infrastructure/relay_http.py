"""Outgoing HTTP of notify: the Discord webhook (fallback relay, ADR 0062) and the bot's REST calls. Stdlib only.

Every send returns a SendResult and never raises: the dispatcher decides from it whether the item leaves the queue,
is retried later or is dropped. A URL holds the secret: it never appears in an error raised from here.
One webhook per project; a recipient is pinged with <@discord_id> so the Discord app rings the phone, and
allowed_mentions limits the ping to the recipients (never @everyone or a role).
"""

from __future__ import annotations

import http.client
import json
import urllib.error
import urllib.request
from collections.abc import Mapping, Sequence
from typing import Any, NamedTuple

TIMEOUT_S = 10.0
WEBHOOK_MAX_CHARS = 2000

# (HTTP status, lower-case headers, body); status 0 = no answer.
Reply = tuple[int, dict[str, str], bytes]


class SendResult(NamedTuple):
    """The outcome of one send."""

    ok: bool
    status: int = 0  # HTTP status, 0 = no answer (network down, timeout)
    retry_after: float = 0.0  # seconds to wait before the next send on this relay
    permanent: bool = False  # True = retrying will never work (bad webhook)


def post_json(url: str, payload: object, timeout: float = TIMEOUT_S) -> Reply:
    """POST *payload* as JSON (webhook)."""
    data = json.dumps(payload).encode("utf-8")
    headers = {"Content-Type": "application/json", "User-Agent": "FLUX-notify/1"}
    return _send(urllib.request.Request(url, data=data, method="POST", headers=headers), timeout)


def request_json(
    method: str,
    url: str,
    payload: object = None,
    *,
    headers: Mapping[str, str] | None = None,
    timeout: float = TIMEOUT_S,
) -> Reply:
    """Any method, optional JSON body and extra headers (Discord bot REST)."""
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    all_headers = {"User-Agent": "DiscordBot (https://flux.local, 1)", **(headers or {})}
    if data is not None:
        all_headers["Content-Type"] = "application/json"
    return _send(urllib.request.Request(url, data=data, method=method, headers=all_headers), timeout)


def classify(status: int, headers: Mapping[str, str], body: bytes) -> SendResult:
    """Common mapping: 2xx ok, 429 / 5xx / no answer retried, other 4xx permanent."""
    if 200 <= status < 300:
        wait = retry_after_s(headers, b"") if headers.get("x-ratelimit-remaining") == "0" else 0.0
        return SendResult(True, status, wait)
    if status == 0 or status == 429 or status >= 500:
        return SendResult(False, status, retry_after_s(headers, body))
    return SendResult(False, status, 0.0, permanent=True)


def retry_after_s(headers: Mapping[str, str], body: bytes) -> float:
    """Seconds from a Retry-After header or a JSON ``retry_after`` field, else 0."""
    for key in ("retry-after", "x-ratelimit-reset-after"):
        try:
            if headers.get(key):
                return max(0.0, float(headers[key]))
        except ValueError:
            pass
    try:
        parsed: Any = json.loads(body or b"{}")
        return max(0.0, float(parsed.get("retry_after", 0)))
    except (ValueError, AttributeError, TypeError):
        return 0.0


def webhook_payload(text: str, user_ids: Sequence[str]) -> dict[str, object]:
    """The webhook message: the recipients pinged first, the ping limited to them."""
    ids: list[str] = []
    for user_id in user_ids:
        cleaned = str(user_id).strip()
        if cleaned.isdigit():
            ids.append(cleaned)

    prefix = " ".join(f"<@{user_id}>" for user_id in ids)
    content = f"{prefix} {text}".strip() if prefix else text
    if len(content) > WEBHOOK_MAX_CHARS:
        content = content[: WEBHOOK_MAX_CHARS - 3] + "..."
    return {"content": content, "allowed_mentions": {"parse": [], "users": ids}}


def send_webhook(webhook_url: str, text: str, user_ids: Sequence[str] = ()) -> SendResult:
    """Post *text* on the project's webhook, pinging *user_ids*."""
    if not webhook_url:
        return SendResult(False, 0, 0.0, permanent=True)
    status, headers, body = post_json(webhook_url, webhook_payload(text, user_ids))
    return classify(status, headers, body)


def _send(request: urllib.request.Request, timeout: float) -> Reply:
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, _lower(response.headers.items()), response.read()
    except urllib.error.HTTPError as exc:
        headers = _lower((exc.headers or {}).items())
        try:
            body = exc.read()
        except (OSError, http.client.HTTPException):
            body = b""
        return exc.code, headers, body
    except (OSError, ValueError, http.client.HTTPException):
        # URLError, timeout, ssl: all "no answer".
        return 0, {}, b""


def _lower(items: object) -> dict[str, str]:
    pairs: Any = items
    lowered: dict[str, str] = {}
    for key, value in pairs:
        lowered[str(key).lower()] = str(value)
    return lowered
