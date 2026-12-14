"""Scheduled jobs: a signed POST to your server on each tick of a cron
expression, in your timezone (ADR-0047)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Optional

from ._http import Credentials, Transport, segment

__all__ = ["Schedule", "ScheduleRun", "SchedulesResource"]

_UNSET: Any = object()


@dataclass
class Schedule:
    id: str
    name: str
    cron: str
    """Five fields (minute hour day month weekday), or ``@daily`` and friends."""
    timezone: str
    url: str
    body: Optional[dict[str, Any]]
    enabled: bool
    next_run_at: Optional[str]
    """The next tick, or ``None`` if the expression never fires again."""
    created_at: str
    updated_at: str
    secret: Optional[str] = None
    """The signing secret. Set only by ``create`` and ``rotate_secret``."""

    @classmethod
    def _from(cls, d: dict[str, Any]) -> "Schedule":
        return cls(
            id=d["id"], name=d["name"], cron=d["cron"], timezone=d["timezone"], url=d["url"],
            body=d.get("body"), enabled=d["enabled"], next_run_at=d.get("next_run_at"),
            created_at=d["created_at"], updated_at=d["updated_at"], secret=d.get("secret"),
        )


@dataclass
class ScheduleRun:
    id: str
    trigger: str
    """``"schedule"`` for a tick, ``"manual"`` for ``run_now``."""
    scheduled_for: str
    status: str
    """``"pending"``, ``"succeeded"`` or ``"failed"``."""
    attempts: int
    last_status: Optional[int]
    last_error: Optional[str]
    next_attempt_at: Optional[str]
    created_at: str
    finished_at: Optional[str]


class SchedulesResource:
    """A project's scheduled jobs. Needs the project owner's account session
    (``client.account.sign_in``); an API key cannot manage them. Runs are
    signed like webhooks: check each one with :func:`verify_webhook`."""

    def __init__(self, transport: Transport, credentials: Callable[[], Credentials], project_id: str) -> None:
        self._transport = transport
        self._credentials = credentials
        self._path = f"/projects/{segment(project_id)}/schedules"

    def create(
        self,
        *,
        name: str,
        cron: str,
        url: str,
        timezone: str = "UTC",
        body: Optional[dict[str, Any]] = None,
    ) -> Schedule:
        """Adds a schedule. Its ``secret`` is returned only now: store it::

            job = client.schedules.create(
                name="nightly cleanup", cron="0 2 * * *", timezone="Africa/Lagos",
                url="https://example.com/jobs/cleanup",
            )
        """
        payload: dict[str, Any] = {"name": name, "cron": cron, "timezone": timezone, "url": url}
        if body is not None:
            payload["body"] = body
        return Schedule._from(self._send("POST", "", payload))

    def list(self) -> list[Schedule]:
        return [Schedule._from(d) for d in self._send("GET", "") or []]

    def get(self, id: str) -> Schedule:
        return Schedule._from(self._send("GET", f"/{segment(id)}"))

    def update(
        self,
        id: str,
        *,
        name: Optional[str] = None,
        cron: Optional[str] = None,
        timezone: Optional[str] = None,
        url: Optional[str] = None,
        body: Any = _UNSET,
        enabled: Optional[bool] = None,
    ) -> Schedule:
        """Changes a schedule, or turns it off and on. ``body=None`` clears
        the body; leaving it out keeps it."""
        payload: dict[str, Any] = {}
        for key, value in (("name", name), ("cron", cron), ("timezone", timezone), ("url", url), ("enabled", enabled)):
            if value is not None:
                payload[key] = value
        if body is not _UNSET:
            payload["body"] = body
        return Schedule._from(self._send("PATCH", f"/{segment(id)}", payload))

    def rotate_secret(self, id: str) -> Schedule:
        """Replaces the signing secret; the old one stops working at once."""
        return Schedule._from(self._send("POST", f"/{segment(id)}/rotate-secret"))

    def delete(self, id: str) -> None:
        self._send("DELETE", f"/{segment(id)}")

    def run_now(self, id: str) -> ScheduleRun:
        """Sends a run within seconds, whether or not the schedule is on."""
        return ScheduleRun(**self._send("POST", f"/{segment(id)}/run"))

    def runs(self, id: str, *, limit: Optional[int] = None) -> list[ScheduleRun]:
        """The schedule's most recent runs, newest first."""
        path = f"/{segment(id)}/runs" + (f"?limit={int(limit)}" if limit else "")
        return [ScheduleRun(**d) for d in self._send("GET", path) or []]

    def _send(self, method: str, path: str, body: Optional[Any] = None) -> Any:
        data, _ = self._transport.send_as(self._credentials(), method, self._path + path, body=body)
        return data
