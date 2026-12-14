"""Account sign-in, and keeping the session's token fresh."""

import json
import threading

import httpx
import pytest
from conftest import build_client, fail, ok

from interlude import InterludeError
from interlude import account as account_module

ME = {"account_id": "acc_1", "email": "dev@example.com"}


def tokens(n: int, expires_in: int = 900) -> dict:
    return {
        "access_token": f"access-{n}",
        "refresh_token": f"refresh-{n}",
        "expires_in": expires_in,
        "account_id": "acc_1",
    }


class FakeAuthAPI:
    """/auth/login, /auth/refresh, /auth/me and /projects, with a token that
    only the latest pair satisfies."""

    def __init__(self, expires_in: int = 900) -> None:
        self.expires_in = expires_in
        self.issued = 0
        self.valid_access: str = ""
        self.paths: list[str] = []
        self.refresh_status = 200
        self.lock = threading.Lock()

    def issue(self) -> httpx.Response:
        self.issued += 1
        self.valid_access = f"access-{self.issued}"
        return ok(tokens(self.issued, self.expires_in))

    def __call__(self, request: httpx.Request) -> httpx.Response:
        request.read()
        with self.lock:
            self.paths.append(request.url.path)
            path = request.url.path
            if path == "/auth/login":
                return self.issue()
            if path == "/auth/refresh":
                if self.refresh_status != 200:
                    return fail(self.refresh_status, "invalid_token")
                body = json.loads(request.content)
                assert body["refresh_token"] == f"refresh-{self.issued}"
                return self.issue()
            if path == "/auth/logout":
                return httpx.Response(204)
            if request.headers.get("Authorization") != f"Bearer {self.valid_access}":
                return fail(401, "invalid_token")
            if path == "/auth/me":
                return ok(ME)
            if path == "/projects":
                return ok([])
            raise AssertionError(path)


def test_sign_in_returns_the_account_and_authorises_later_calls():
    api = FakeAuthAPI()
    client = build_client(api)

    account = client.account.sign_in(email="dev@example.com", password="pw")

    assert account.account_id == "acc_1"
    assert account.email == "dev@example.com"
    assert client.projects.list() == []
    assert api.paths == ["/auth/login", "/auth/me", "/projects"]


def test_a_token_near_expiry_is_refreshed_before_it_is_sent():
    # expires_in inside the refresh skew: stale the moment it arrives.
    api = FakeAuthAPI(expires_in=int(account_module.REFRESH_SKEW_SECONDS) - 1)
    client = build_client(api)
    client.account.sign_in(email="dev@example.com", password="pw")
    api.paths.clear()

    client.projects.list()

    assert api.paths == ["/auth/refresh", "/projects"]


def test_a_refused_token_is_renewed_and_the_request_sent_once_more():
    api = FakeAuthAPI()
    client = build_client(api)
    client.account.sign_in(email="dev@example.com", password="pw")
    # The server revoked it early; the local expiry still calls it fresh.
    api.valid_access = "something-else"
    api.paths.clear()

    client.projects.list()

    assert api.paths == ["/projects", "/auth/refresh", "/projects"]


def test_a_refused_refresh_token_ends_the_session():
    api = FakeAuthAPI(expires_in=1)
    client = build_client(api)
    client.account.sign_in(email="dev@example.com", password="pw")
    api.refresh_status = 401

    with pytest.raises(InterludeError) as excinfo:
        client.projects.list()

    assert excinfo.value.status_code == 401
    assert client.account.signed_in is False


def test_a_failed_refresh_for_any_other_reason_keeps_the_session():
    api = FakeAuthAPI(expires_in=1)
    client = build_client(api)
    client.account.sign_in(email="dev@example.com", password="pw")
    api.refresh_status = 503

    with pytest.raises(InterludeError) as excinfo:
        client.projects.list()

    assert excinfo.value.status_code == 503
    assert client.account.signed_in is True


def test_concurrent_callers_share_one_refresh():
    """The server rotates refresh tokens, so overlapping refreshes would
    revoke each other's token. FakeAuthAPI asserts every refresh presents the
    latest one."""
    api = FakeAuthAPI(expires_in=1)
    client = build_client(api)
    client.account.sign_in(email="dev@example.com", password="pw")
    # From now on, issued tokens stay fresh; only the current one is stale.
    api.expires_in = 900
    api.paths.clear()
    errors: list[BaseException] = []

    def call():
        try:
            client.projects.list()
        except BaseException as exc:  # noqa: BLE001 - surfaced below
            errors.append(exc)

    threads = [threading.Thread(target=call) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert errors == []
    assert api.paths.count("/auth/refresh") == 1


def test_sign_out_tells_the_server_and_forgets_the_session():
    api = FakeAuthAPI()
    client = build_client(api)
    client.account.sign_in(email="dev@example.com", password="pw")

    client.account.sign_out()

    assert api.paths[-1] == "/auth/logout"
    assert client.account.signed_in is False
    with pytest.raises(InterludeError) as excinfo:
        client.projects.list()
    assert excinfo.value.code == "access_token_required"


def test_a_static_access_token_is_never_refreshed():
    api = FakeAuthAPI()
    client = build_client(api, access_token="stale-token")

    with pytest.raises(InterludeError) as excinfo:
        client.projects.list()

    assert excinfo.value.status_code == 401
    assert "/auth/refresh" not in api.paths
