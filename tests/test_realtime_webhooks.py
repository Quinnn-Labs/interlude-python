"""Realtime changes and webhooks (ADR-0043)."""

import hashlib
import hmac
import json
import time

import httpx
import pytest
from conftest import Recorder, build_client, fail, ok

from interlude import InterludeError, verify_webhook

API_KEY = "il_sk_v1_secret"
CHANGES = "/projects/proj_1/tables/orders/changes"


def sse(*frames: str) -> httpx.Response:
    return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, content="".join(frames).encode())


def test_changes_yields_rows_with_the_api_key():
    rec = Recorder(sse(
        "retry: 3000\n\n",
        'event: ready\ndata: {"table":"orders"}\n\n',
        ": ping\n\n",
        'event: insert\ndata: {"type":"insert","table":"orders","record":{"id":"r1"},"old_record":null}\n\n',
        'event: delete\ndata: {"type":"delete","table":"orders","record":null,"old_record":{"id":"r0"}}\n\n',
    ))
    client = build_client(rec, project_id="proj_1", api_key=API_KEY)

    stream = client.table("orders").changes(["INSERT", "delete"])
    first, second = next(stream), next(stream)

    assert (first.type, first.record) == ("insert", {"id": "r1"})
    assert (second.type, second.old_record) == ("delete", {"id": "r0"})
    assert rec.last.url.path == CHANGES
    assert rec.last.url.params["events"] == "insert,delete"
    assert rec.last.headers["X-API-Key"] == API_KEY


def test_changes_stops_when_realtime_is_off():
    rec = Recorder(fail(409, "realtime_not_enabled"))
    client = build_client(rec, project_id="proj_1", api_key=API_KEY)
    with pytest.raises(InterludeError) as exc:
        next(client.table("orders").changes())
    assert exc.value.code == "realtime_not_enabled"


def test_changes_refuses_unknown_events():
    client = build_client(Recorder(ok(None)), project_id="proj_1", api_key=API_KEY)
    with pytest.raises(InterludeError):
        client.table("orders").changes(["truncate"])


def _sign(secret: str, t: int, body: bytes) -> str:
    return f"t={t},v1=" + hmac.new(secret.encode(), str(t).encode() + b"." + body, hashlib.sha256).hexdigest()


def test_verify_webhook_accepts_a_genuine_request():
    body = json.dumps({"id": "7", "type": "insert", "record": {"id": "r1"}}).encode()
    event = verify_webhook(body, _sign("whsec_s", int(time.time()), body), "whsec_s")
    assert event["record"] == {"id": "r1"}


@pytest.mark.parametrize("case", ["wrong_secret", "tampered", "old", "missing"])
def test_verify_webhook_refuses(case):
    body = b'{"id":"7"}'
    now = int(time.time())
    signature = {
        "wrong_secret": _sign("whsec_other", now, body),
        "tampered": _sign("whsec_s", now, b'{"id":"8"}'),
        "old": _sign("whsec_s", now - 3600, body),
        "missing": None,
    }[case]
    with pytest.raises(InterludeError) as exc:
        verify_webhook(body, signature, "whsec_s")
    assert exc.value.code == "invalid_signature"


def test_webhooks_use_the_account_session():
    rec = Recorder(ok({
        "id": "w1", "table": "orders", "events": ["insert"], "url": "https://x.test/h",
        "enabled": True, "created_at": "c", "updated_at": "u", "secret": "whsec_1",
    }, status=201))
    client = build_client(rec, access_token="acct-token", project_id="proj_1")

    hook = client.webhooks.create(table="orders", events=["insert"], url="https://x.test/h")

    assert hook.secret == "whsec_1"
    assert rec.last.url.path == "/projects/proj_1/webhooks"
    assert rec.last.headers["Authorization"] == "Bearer acct-token"
    assert "X-API-Key" not in rec.last.headers
    assert json.loads(rec.last.content) == {"table": "orders", "events": ["insert"], "url": "https://x.test/h"}


def test_webhooks_need_an_account_session():
    client = build_client(Recorder(ok(None)), project_id="proj_1", api_key=API_KEY)
    with pytest.raises(InterludeError):
        client.webhooks.list()


# -- scheduled jobs (ADR-0047) ---------------------------------------------

SCHEDULE = {
    "id": "s1", "name": "nightly", "cron": "0 2 * * *", "timezone": "Africa/Lagos",
    "url": "https://x.test/job", "body": None, "enabled": True,
    "next_run_at": "2026-12-13T01:00:00Z", "created_at": "c", "updated_at": "u",
}


def test_schedules_use_the_account_session():
    rec = Recorder(ok({**SCHEDULE, "secret": "whsec_1"}, status=201))
    client = build_client(rec, access_token="acct-token", project_id="proj_1")

    job = client.schedules.create(name="nightly", cron="0 2 * * *", timezone="Africa/Lagos", url="https://x.test/job")

    assert job.secret == "whsec_1" and job.next_run_at == "2026-12-13T01:00:00Z"
    assert rec.last.url.path == "/projects/proj_1/schedules"
    assert rec.last.headers["Authorization"] == "Bearer acct-token"
    assert json.loads(rec.last.content) == {
        "name": "nightly", "cron": "0 2 * * *", "timezone": "Africa/Lagos", "url": "https://x.test/job",
    }


def test_schedule_update_clears_the_body_only_when_asked():
    rec = Recorder(ok(SCHEDULE))
    client = build_client(rec, access_token="acct-token", project_id="proj_1")

    client.schedules.update("s1", enabled=False)
    assert json.loads(rec.last.content) == {"enabled": False}
    client.schedules.update("s1", body=None)
    assert json.loads(rec.last.content) == {"body": None}


def test_schedules_need_an_account_session():
    client = build_client(Recorder(ok(None)), project_id="proj_1", api_key=API_KEY)
    with pytest.raises(InterludeError):
        client.schedules.list()
