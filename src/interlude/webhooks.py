"""Webhooks: a table's changes POSTed to your server, signed."""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from typing import Any, Callable, Iterable, Optional, Union

from ._http import Credentials, Transport, segment
from .errors import InterludeError
from .realtime import normalize_events

__all__ = ["Webhook", "WebhookDelivery", "WebhooksResource", "verify_webhook"]


@dataclass
class Webhook:
    id: str
    table: str
    events: list[str]
    url: str
    enabled: bool
    created_at: str
    updated_at: str
    secret: Optional[str] = None
    """The signing secret. Set only by ``create`` and ``rotate_secret``."""

    @classmethod
    def _from(cls, d: dict[str, Any]) -> "Webhook":
        return cls(
            id=d["id"], table=d["table"], events=list(d["events"]), url=d["url"],
            enabled=d["enabled"], created_at=d["created_at"], updated_at=d["updated_at"],
            secret=d.get("secret"),
        )


@dataclass
class WebhookDelivery:
    id: str
    event: str
    status: str
    """``"pending"``, ``"delivered"`` or ``"failed"``."""
    attempts: int
    last_status: Optional[int]
    last_error: Optional[str]
    next_attempt_at: Optional[str]
    created_at: str
    delivered_at: Optional[str]


class WebhooksResource:
    """A project's webhooks. Needs the project owner's account session
    (``client.account.sign_in``); an API key cannot manage them."""

    def __init__(self, transport: Transport, credentials: Callable[[], Credentials], project_id: str) -> None:
        self._transport = transport
        self._credentials = credentials
        self._path = f"/projects/{segment(project_id)}/webhooks"

    def create(self, *, table: str, events: Iterable[str], url: str) -> Webhook:
        """Adds a webhook. Its ``secret`` is returned only now: store it, and
        check each request with :func:`verify_webhook`."""
        body = {"table": table, "events": normalize_events(events), "url": url}
        return Webhook._from(self._send("POST", "", body))

    def list(self) -> list[Webhook]:
        return [Webhook._from(d) for d in self._send("GET", "") or []]

    def get(self, id: str) -> Webhook:
        return Webhook._from(self._send("GET", f"/{segment(id)}"))

    def update(
        self,
        id: str,
        *,
        events: Optional[Iterable[str]] = None,
        url: Optional[str] = None,
        enabled: Optional[bool] = None,
    ) -> Webhook:
        """Changes a webhook's events or URL, or turns it off and on."""
        body: dict[str, Any] = {}
        if events is not None:
            body["events"] = normalize_events(events)
        if url is not None:
            body["url"] = url
        if enabled is not None:
            body["enabled"] = enabled
        return Webhook._from(self._send("PATCH", f"/{segment(id)}", body))

    def rotate_secret(self, id: str) -> Webhook:
        """Replaces the signing secret; the old one stops working at once."""
        return Webhook._from(self._send("POST", f"/{segment(id)}/rotate-secret"))

    def delete(self, id: str) -> None:
        self._send("DELETE", f"/{segment(id)}")

    def deliveries(self, id: str, *, limit: Optional[int] = None) -> list[WebhookDelivery]:
        """The webhook's most recent deliveries, newest first."""
        path = f"/{segment(id)}/deliveries" + (f"?limit={int(limit)}" if limit else "")
        return [WebhookDelivery(**d) for d in self._send("GET", path) or []]

    def _send(self, method: str, path: str, body: Optional[Any] = None) -> Any:
        data, _ = self._transport.send_as(self._credentials(), method, self._path + path, body=body)
        return data


def verify_webhook(
    body: Union[bytes, str],
    signature: Optional[str],
    secret: str,
    *,
    tolerance_seconds: int = 300,
) -> dict[str, Any]:
    """Checks that a webhook request came from Interlude and is recent, and
    returns its payload. Raises :class:`InterludeError` with code
    ``invalid_signature`` otherwise.

    Pass the body exactly as received, before parsing it::

        @app.post("/hooks/interlude")
        def hook(request):
            event = verify_webhook(request.body, request.headers.get("Interlude-Signature"),
                                   os.environ["INTERLUDE_WEBHOOK_SECRET"])
            if event["type"] == "insert":
                handle_new_order(event["record"])
            return Response(status=204)
    """
    def invalid(why: str) -> InterludeError:
        return InterludeError("invalid_signature", f"webhook signature is not valid: {why}", 0)

    raw = body.encode() if isinstance(body, str) else body
    parts = dict(p.split("=", 1) for p in (signature or "").split(",") if "=" in p)
    t, v1 = parts.get("t", "").strip(), parts.get("v1", "").strip()
    if not t or not v1:
        raise invalid("the Interlude-Signature header is missing or malformed")
    try:
        sent = int(t)
    except ValueError:
        raise invalid("the Interlude-Signature header is malformed") from None
    if abs(time.time() - sent) > tolerance_seconds:
        raise invalid("the request is too old, or this machine's clock is wrong")
    expected = hmac.new(secret.encode(), t.encode() + b"." + raw, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, v1):
        raise invalid("it does not match this secret")
    return json.loads(raw)
