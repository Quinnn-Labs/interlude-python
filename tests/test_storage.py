"""The data plane: files."""

import io
import json

import httpx
import pytest
from conftest import build_client, ok

from interlude import InterludeError

API_KEY = "il_sk_v1_secret"
OBJECTS = "/projects/proj_1/storage/objects"
PUT_URL = "https://b2.test/bucket/obj_1?X-Amz-Signature=abc"
OBJECT = {
    "id": "obj_1",
    "project_id": "proj_1",
    "provider": "b2",
    "file_name": "notes.txt",
    "content_type": "text/plain",
    "size_bytes": 5,
    "created_at": "2026-11-14T10:00:00.123456789Z",
}


class FakeStorage:
    """The API and object storage, side by side."""

    def __init__(self, put_status: int = 200) -> None:
        self.requests: list[httpx.Request] = []
        self.put_status = put_status

    def __call__(self, request: httpx.Request) -> httpx.Response:
        request.read()
        self.requests.append(request)
        if request.url.host == "b2.test":
            return httpx.Response(self.put_status)
        if request.method == "POST" and request.url.path == OBJECTS:
            return ok({"object_id": "obj_1", "put_url": PUT_URL}, status=201)
        if request.url.path == f"{OBJECTS}/obj_1/confirm":
            return ok(OBJECT)
        raise AssertionError(f"unexpected {request.method} {request.url}")


def client(handler):
    return build_client(handler, project_id="proj_1", api_key=API_KEY)


def test_upload_bytes_runs_the_three_steps():
    fake = FakeStorage()

    obj = client(fake).storage.upload(b"hello", file_name="notes.txt")

    presign, put, confirm = fake.requests
    assert json.loads(presign.content) == {
        "file_name": "notes.txt", "content_type": "text/plain", "size_bytes": 5, "public": False,
    }
    assert presign.headers["X-API-Key"] == API_KEY

    assert put.method == "PUT"
    assert str(put.url) == PUT_URL
    assert put.content == b"hello"
    assert put.headers["Content-Length"] == "5"
    # The presigned URL is the authorisation; no Interlude credential leaks
    # to object storage.
    assert "X-API-Key" not in put.headers
    assert "Authorization" not in put.headers

    assert json.loads(confirm.content) == {"file_name": "notes.txt", "content_type": "text/plain"}
    assert obj.id == "obj_1"
    assert obj.size_bytes == 5
    # Nine fractional digits, as Go writes them, parse on every supported Python.
    assert obj.created_at.microsecond == 123456


def test_upload_a_path_takes_its_name_and_size(tmp_path):
    path = tmp_path / "report.pdf"
    path.write_bytes(b"%PDF-1")
    fake = FakeStorage()

    client(fake).storage.upload(path)

    assert json.loads(fake.requests[0].content) == {
        "file_name": "report.pdf", "content_type": "application/pdf", "size_bytes": 6, "public": False,
    }
    assert fake.requests[1].content == b"%PDF-1"


def test_upload_a_file_object_from_its_current_position():
    handle = io.BytesIO(b"skip-hello")
    handle.seek(5)
    fake = FakeStorage()

    client(fake).storage.upload(handle, file_name="x.bin", content_type="application/x-test")

    body = json.loads(fake.requests[0].content)
    assert body["size_bytes"] == 5
    assert body["content_type"] == "application/x-test"
    assert fake.requests[1].content == b"hello"


def test_upload_bytes_without_a_name_is_refused_before_sending():
    fake = FakeStorage()

    with pytest.raises(InterludeError) as excinfo:
        client(fake).storage.upload(b"hello")

    assert excinfo.value.code == "file_name_required"
    assert fake.requests == []


def test_a_refused_put_is_upload_failed_and_nothing_is_confirmed():
    fake = FakeStorage(put_status=403)

    with pytest.raises(InterludeError) as excinfo:
        client(fake).storage.upload(b"hello", file_name="notes.txt")

    assert excinfo.value.code == "upload_failed"
    assert excinfo.value.status_code == 403
    assert len(fake.requests) == 2


def test_list_get_delete():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and request.url.path == OBJECTS:
            return ok({"objects": [OBJECT]})
        if request.method == "GET":
            return ok({"object": OBJECT, "download_url": "https://b2.test/dl"})
        return httpx.Response(204)

    storage = client(handler).storage

    assert [o.id for o in storage.list()] == ["obj_1"]
    assert storage.get("obj_1").download_url == "https://b2.test/dl"
    assert storage.delete("obj_1") is None


def test_a_public_upload_returns_its_permanent_link():
    class Public(FakeStorage):
        def __call__(self, request):
            response = super().__call__(request)
            if request.url.path.endswith("/confirm"):
                return ok({**OBJECT, "public": True, "end_user_id": None})
            return response

    fake = Public()
    obj = client(fake).storage.upload(b"hello", file_name="notes.txt", public=True)

    assert json.loads(fake.requests[0].content)["public"] is True
    assert obj.public is True
    assert obj.url == "https://api.test/projects/proj_1/storage/public/obj_1"


def test_public_url_makes_no_request():
    def refuse(request):
        raise AssertionError("public_url must not send a request")

    assert client(refuse).storage.public_url("a/b") == "https://api.test/projects/proj_1/storage/public/a%2Fb"


def test_set_access_sends_the_rules_and_returns_what_was_saved():
    seen = []

    def handler(request):
        request.read()
        seen.append(request)
        return ok({"end_user_uploads": True, "max_file_bytes": 5242880, "max_user_bytes": 52428800, "content_types": ["image/png"]})

    saved = client(handler).storage.set_access(end_user_uploads=True, content_types=["image/png"])

    assert seen[0].method == "PUT"
    assert seen[0].url.path == "/projects/proj_1/storage/access"
    assert json.loads(seen[0].content) == {
        "end_user_uploads": True, "max_file_bytes": 0, "max_user_bytes": 0, "content_types": ["image/png"],
    }
    assert saved.end_user_uploads is True
    assert saved.max_file_bytes == 5242880
    assert saved.content_types == ["image/png"]
