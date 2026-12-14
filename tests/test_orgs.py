"""Organizations (ADR-0044)."""

import json

import pytest
from conftest import Recorder, build_client, ok

API_KEY = "il_sk_v1_secret"
PUBLISHABLE_KEY = "il_pk_v1_public"
ORG = {"id": "o1", "name": "Acme", "role": "owner", "created_at": "c", "updated_at": "u"}


def test_as_user_acts_as_the_user():
    rec = Recorder(ok(ORG, status=201))
    client = build_client(rec, project_id="proj_1", api_key=API_KEY, publishable_key=PUBLISHABLE_KEY)

    org = client.as_user("user-token").orgs.create("Acme")

    assert org.role == "owner"
    assert rec.last.url.path == "/projects/proj_1/orgs"
    assert rec.last.headers["Authorization"] == "Bearer user-token"
    assert rec.last.headers["X-Publishable-Key"] == PUBLISHABLE_KEY
    assert "X-API-Key" not in rec.last.headers
    assert json.loads(rec.last.content) == {"name": "Acme"}


def test_the_project_names_the_owner():
    rec = Recorder(ok({**ORG, "role": None}, status=201))
    client = build_client(rec, project_id="proj_1", api_key=API_KEY)

    org = client.orgs.create("Acme", owner_id="u9")

    assert org.role is None
    assert rec.last.headers["X-API-Key"] == API_KEY
    assert json.loads(rec.last.content) == {"name": "Acme", "owner_id": "u9"}


def test_invites_and_members_map_their_fields():
    rec = Recorder(
        ok({"id": "i1", "org_id": "o1", "email": "b@x.test", "role": "admin", "created_at": "c", "expires_at": "e"}, status=201),
        ok([{"user_id": "u1", "role": "owner", "email": None, "display_name": "Ada", "joined_at": "j"}]),
    )
    orgs = build_client(rec, project_id="proj_1", api_key=API_KEY).orgs

    invite = orgs.invite("o1", "b@x.test", "admin")
    members = orgs.members("o1")

    assert invite.email == "b@x.test" and invite.org_name is None
    assert members[0].display_name == "Ada"


def test_set_access_sends_the_org_column():
    rec = Recorder(ok({}))
    client = build_client(rec, access_token="acct-token", project_id="proj_1")
    client.table("docs").set_access(org_column="org_id", select="org", insert="org", update="org_admin", delete="org_admin")
    body = json.loads(rec.last.content)
    assert body["org_column"] == "org_id" and body["update"] == "org_admin"
