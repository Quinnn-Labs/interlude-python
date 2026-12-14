"""Checking an end user's token from a server."""

import pytest
from conftest import Recorder, build_client, fail, ok

from interlude import InterludeError

PUBLISHABLE_KEY = "il_pk_v1_public"
USER = {
    "id": "eu_1",
    "project_id": "proj_1",
    "email": "ada@example.com",
    "display_name": "Ada",
    "avatar_url": None,
    "email_verified": True,
    "last_sign_in_at": "2026-11-14T09:00:00Z",
    "disabled_at": None,
    "created_at": "2026-11-01T09:00:00Z",
}


def client(recorder):
    return build_client(
        recorder, project_id="proj_1", publishable_key=PUBLISHABLE_KEY, api_key="il_sk_v1_s"
    )


def test_get_user_asks_the_project_who_the_token_belongs_to():
    rec = Recorder(ok(USER))

    user = client(rec).auth.get_user("user.jwt.token")

    assert rec.last.url.path == "/projects/proj_1/auth/me"
    assert rec.last.headers["Authorization"] == "Bearer user.jwt.token"
    assert rec.last.headers["X-Publishable-Key"] == PUBLISHABLE_KEY
    assert "X-API-Key" not in rec.last.headers
    assert user.id == "eu_1"
    assert user.email_verified is True
    assert user.last_sign_in_at is not None


def test_an_invalid_token_is_a_401():
    rec = Recorder(fail(401, "invalid_token"))

    with pytest.raises(InterludeError) as excinfo:
        client(rec).as_user("expired").get_user()

    assert excinfo.value.status_code == 401
    assert excinfo.value.code == "invalid_token"


def test_get_user_needs_the_publishable_key():
    rec = Recorder(ok(USER))

    with pytest.raises(InterludeError) as excinfo:
        build_client(rec, project_id="proj_1").auth.get_user("t")

    assert excinfo.value.code == "publishable_key_required"
    assert rec.requests == []


@pytest.mark.parametrize(
    "options, mistake",
    [
        ({"api_key": "il_pk_v1_x"}, "publishable key was passed as api_key"),
        ({"publishable_key": "il_sk_v1_x"}, "secret API key was passed as publishable_key"),
    ],
)
def test_keys_in_the_wrong_place_are_refused(options, mistake):
    with pytest.raises(ValueError) as excinfo:
        build_client(Recorder(ok(None)), **options)
    assert mistake in str(excinfo.value)


@pytest.mark.parametrize("header", ["Bearer user.jwt.token", "bearer   user.jwt.token ", "user.jwt.token"])
def test_get_user_takes_the_authorization_header_as_it_arrives(header):
    rec = Recorder(ok(USER))

    client(rec).auth.get_user(header)

    assert rec.last.headers["Authorization"] == "Bearer user.jwt.token"


@pytest.mark.parametrize("missing", [None, "", "Bearer ", "  "])
def test_get_user_without_a_token_is_refused_before_sending(missing):
    rec = Recorder(ok(USER))

    with pytest.raises(InterludeError) as err:
        client(rec).auth.get_user(missing)

    assert err.value.code == "access_token_required"
    assert rec.requests == []
