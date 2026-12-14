"""Authentication contract tests for the Interlude Python SDK.

Projects and API keys are control-plane routes, which the API gates to
account principals (JWT). These pin that the client sends the credential the
server actually accepts, and refuses the one it does not.
"""

import httpx
import pytest

from interlude.client import Client
from interlude.models import ClientError, CreateProjectRequest

ACCESS_TOKEN = "header.payload.signature"


def make_client(handler, token=ACCESS_TOKEN):
    """Build a Client whose transport is driven by `handler`."""
    transport = httpx.MockTransport(handler)
    return Client(
        token,
        base_url="https://api.test",
        http_client=httpx.Client(transport=transport),
    )


def test_control_plane_request_sends_bearer_access_token():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["authorization"] = request.headers.get("Authorization")
        seen["x_api_key"] = request.headers.get("X-API-Key")
        seen["content_type"] = request.headers.get("Content-Type")
        return httpx.Response(
            200,
            json={"data": [{"id": "proj_1", "name": "My App", "slug": "my-app",
                            "region": "eu-nuremberg-1",
                            "created_at": "2026-01-01T00:00:00Z",
                            "updated_at": "2026-01-01T00:00:00Z"}]},
        )

    projects = make_client(handler).projects.list()

    assert seen["authorization"] == f"Bearer {ACCESS_TOKEN}"
    # X-API-Key belongs to the data-plane routes this SDK does not expose.
    assert seen["x_api_key"] is None
    assert seen["content_type"] == "application/json"
    assert len(projects) == 1
    assert projects[0].id == "proj_1"


def test_create_project_succeeds_over_authenticated_request():
    """One full successful request through the supported auth flow."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.headers.get("Authorization") != f"Bearer {ACCESS_TOKEN}":
            return httpx.Response(
                401,
                json={"error": {"code": "unauthenticated",
                                "message": "authentication required"}},
            )
        return httpx.Response(
            201,
            json={"data": {"id": "proj_new", "name": "My App", "slug": "my-app",
                           "region": "eu-nuremberg-1",
                           "created_at": "2026-01-01T00:00:00Z",
                           "updated_at": "2026-01-01T00:00:00Z"}},
        )

    project = make_client(handler).projects.create(
        CreateProjectRequest(name="My App", slug="my-app")
    )
    assert project.id == "proj_new"


def test_project_api_key_is_rejected_with_explanation():
    """The mistake that made this SDK unusable is now refused up front."""
    with pytest.raises(ValueError) as excinfo:
        Client("il_sk_v1_abcdefghijklmnop")

    message = str(excinfo.value)
    assert "project API key" in message
    assert "api_key=" in message


def test_account_call_without_account_credential_is_refused_before_sending():
    """A client may be built for the data plane alone; account work then
    fails with an explanation, not an opaque 401 from the server."""
    sent = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(200, json={"data": []})

    with pytest.raises(ClientError) as excinfo:
        make_client(handler, token=None).projects.list()

    assert excinfo.value.code == "access_token_required"
    assert excinfo.value.status_code == 0
    assert sent == []


def test_api_error_envelope_is_surfaced():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            403,
            json={"error": {"code": "insufficient_permissions",
                            "message": "you do not have permission to perform this action"}},
        )

    with pytest.raises(ClientError) as excinfo:
        make_client(handler).projects.list()

    assert excinfo.value.code == "insufficient_permissions"
    assert excinfo.value.status_code == 403


def test_non_json_error_response_does_not_crash():
    """A proxy answering with HTML must still surface as a ClientError."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(502, text="<html><body>Bad Gateway</body></html>")

    with pytest.raises(ClientError) as excinfo:
        make_client(handler).projects.list()

    assert excinfo.value.status_code == 502
    assert excinfo.value.code == "unknown_error"


def test_empty_error_body_does_not_crash():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, content=b"")

    with pytest.raises(ClientError) as excinfo:
        make_client(handler).projects.list()

    assert excinfo.value.status_code == 500
