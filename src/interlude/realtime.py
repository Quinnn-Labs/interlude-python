"""Realtime row changes, over Server-Sent Events."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import Any, Callable, Iterable, Iterator, Optional

import httpx

from ._http import Credentials, Transport
from .errors import InterludeError

__all__ = ["RowChange"]

_EVENTS = ("insert", "update", "delete")
# Codes that reconnecting cannot fix.
_FATAL = {400, 403, 404, 409}


@dataclass
class RowChange:
    """One change to a table's rows."""

    type: str
    """``"insert"``, ``"update"`` or ``"delete"``."""
    table: str
    record: Optional[dict[str, Any]]
    """The row as the caller may read it now. ``None`` for a delete."""
    old_record: Optional[dict[str, Any]]
    """For a delete, ``{"id": ...}``. ``None`` otherwise."""


def normalize_events(events: Optional[Iterable[str]]) -> list[str]:
    if events is None:
        return list(_EVENTS)
    wanted = {e.lower() for e in events}
    if not wanted or not wanted <= set(_EVENTS):
        raise InterludeError(
            "invalid_events", "events must be one or more of insert, update, delete", 0
        )
    return [e for e in _EVENTS if e in wanted]


def stream_changes(
    transport: Transport,
    credentials: Callable[[], Credentials],
    path: str,
    events: list[str],
) -> Iterator[RowChange]:
    """Yields changes for as long as the caller iterates, reconnecting after
    a drop, a server restart or the server's periodic close, each time with
    fresh credentials. Changes made while disconnected are not replayed.
    Raises :class:`InterludeError` when the stream cannot continue."""
    params = None if len(events) == 3 else [("events", ",".join(events))]
    backoff = 1.0
    while True:
        creds = credentials()
        token = creds.tokens.get() if creds.tokens else None
        headers = {"Accept": "text/event-stream"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if creds.api_key:
            headers["X-API-Key"] = creds.api_key
        if creds.publishable_key:
            headers["X-Publishable-Key"] = creds.publishable_key

        closed = False
        try:
            with transport.http.stream(
                "GET",
                f"{transport.base_url}{path}",
                headers=headers,
                params=params,
                # Reads wait for changes, so no read timeout; pings arrive
                # every 25 seconds, and a dead connection ends the read.
                timeout=httpx.Timeout(30.0, read=None),
            ) as response:
                if response.status_code >= 400:
                    response.read()
                    err = _error(response)
                    if response.status_code == 401 and token and creds.tokens is not None:
                        if creds.tokens.renew(token):
                            continue
                    if response.status_code in _FATAL or response.status_code == 401:
                        raise err
                else:
                    for event, data in _frames(response.iter_lines()):
                        if event == "ready":
                            backoff = 1.0
                        elif event == "close":
                            closed = True
                            break
                        elif event in _EVENTS and data:
                            body = json.loads(data)
                            yield RowChange(
                                type=body["type"],
                                table=body["table"],
                                record=body.get("record"),
                                old_record=body.get("old_record"),
                            )
        except httpx.TransportError:
            pass
        if not closed:
            time.sleep(backoff)
            backoff = min(backoff * 2, 30.0)


def _frames(lines: Iterator[str]) -> Iterator[tuple[Optional[str], Optional[str]]]:
    event: Optional[str] = None
    data: list[str] = []
    for line in lines:
        if line == "":
            if event is not None or data:
                yield event, "\n".join(data) if data else None
            event, data = None, []
        elif line.startswith("event:"):
            event = line[6:].strip()
        elif line.startswith("data:"):
            data.append(line[5:].lstrip(" "))


def _error(response: httpx.Response) -> InterludeError:
    try:
        error = response.json().get("error") or {}
    except ValueError:
        error = {}
    return InterludeError(
        error.get("code") or "unknown_error",
        error.get("message") or f"realtime request failed with status {response.status_code}",
        response.status_code,
    )
