"""The data plane: a project's files."""

from __future__ import annotations

import io
import mimetypes
import os
from typing import IO, Any, Callable, Optional, Union

import httpx

from . import _parse
from ._http import Credentials, Transport, segment
from .errors import InterludeError
from .models import StorageAccess, StorageObject

#: What upload() accepts: the bytes themselves, a path, or a binary file
#: object opened for reading.
Uploadable = Union[bytes, bytearray, memoryview, str, "os.PathLike[str]", IO[bytes]]


class StorageClient:
    """Uploads, lists, fetches and deletes a project's files.

    Needs the project's API key, or an account. A browser app's end users
    upload through the JavaScript SDK, when the project lets them
    (``set_access``).
    """

    def __init__(
        self,
        transport: Transport,
        credentials: Callable[[], Credentials],
        project_id: str,
    ) -> None:
        self._transport = transport
        self._credentials = credentials
        self._project = f"/projects/{segment(project_id)}/storage"
        self._path = self._project + "/objects"

    def upload(
        self,
        file: Uploadable,
        *,
        file_name: Optional[str] = None,
        content_type: Optional[str] = None,
        public: bool = False,
    ) -> StorageObject:
        """Uploads a file in one call, and returns its metadata.

        ``file`` is the bytes, a path, or a binary file object. Paths and
        named files supply ``file_name`` themselves; raw bytes need it.
        ``content_type`` defaults to a guess from the file name. A ``public``
        file can be opened by anyone with its ``url``, without a key.

        Behind this are three HTTP requests: ask the API for a presigned URL,
        PUT the bytes to it, then confirm. The bytes go straight to storage,
        never through the API, and the size is checked there before the file
        counts.
        """
        if isinstance(file, (str, os.PathLike)):
            with open(file, "rb") as handle:
                return self.upload(
                    handle,
                    file_name=file_name or os.path.basename(os.fspath(file)),
                    content_type=content_type,
                    public=public,
                )

        if isinstance(file, (bytes, bytearray, memoryview)):
            content: Union[bytes, IO[bytes]] = bytes(file)
            size = len(content)
        else:
            file_name = file_name or _name_of(file)
            content, size = _sized(file)

        if not file_name:
            raise InterludeError(
                "file_name_required",
                "file_name is required when uploading bytes or an unnamed file",
                0,
            )
        content_type = (
            content_type
            or mimetypes.guess_type(file_name)[0]
            or "application/octet-stream"
        )

        presigned, _ = self._send(
            "POST",
            "",
            body={
                "file_name": file_name,
                "content_type": content_type,
                "size_bytes": size,
                "public": public,
            },
        )

        # Straight to object storage. No Interlude credential goes on this
        # request: the URL itself is the authorisation.
        try:
            put = self._transport.http.put(
                presigned["put_url"],
                content=content,
                headers={"Content-Type": content_type, "Content-Length": str(size)},
            )
        except httpx.TransportError as exc:
            raise InterludeError(
                "network_error", "could not reach storage to upload the file", 0
            ) from exc
        if put.status_code >= 400:
            raise InterludeError(
                "upload_failed",
                f"upload failed with status {put.status_code}",
                put.status_code,
            )

        confirmed, _ = self._send(
            "POST",
            f"/{segment(presigned['object_id'])}/confirm",
            body={"file_name": file_name, "content_type": content_type},
        )
        return self._object(confirmed)

    def list(self) -> list[StorageObject]:
        """Every file in the project."""
        data, _ = self._send("GET", "")
        return [self._object(o) for o in data.get("objects") or []]

    def get(self, id: str) -> StorageObject:
        """A file's metadata, with a presigned ``download_url`` that expires."""
        data, _ = self._send("GET", f"/{segment(id)}")
        return self._object(data["object"], data.get("download_url"))

    def delete(self, id: str) -> None:
        self._send("DELETE", f"/{segment(id)}")

    def public_url(self, id: str) -> str:
        """The permanent link to a public file. Anyone can open it, with no
        key or session; a file that is not public answers 404. Makes no
        request."""
        return f"{self._transport.base_url}{self._project}/public/{segment(id)}"

    def get_access(self) -> StorageAccess:
        """What the project lets its end users upload. Needs an account
        session (``client.account.sign_in``), not the API key."""
        data, _ = self._transport.send_as(self._credentials(), "GET", self._project + "/access")
        return _parse.storage_access(data)

    def set_access(
        self,
        *,
        end_user_uploads: bool,
        max_file_bytes: Optional[int] = None,
        max_user_bytes: Optional[int] = None,
        content_types: Optional[list[str]] = None,
    ) -> StorageAccess:
        """Lets the project's end users upload from a browser app, within
        limits, or stops them. Needs the project owner's (or an admin's)
        account session, not the API key. Files already uploaded stay.

        ``max_file_bytes`` defaults to 5 MB and ``max_user_bytes`` to 50 MB.
        ``content_types`` lists the media types accepted, such as
        ``"image/png"``; empty accepts any.
        """
        data, _ = self._transport.send_as(
            self._credentials(),
            "PUT",
            self._project + "/access",
            body={
                "end_user_uploads": end_user_uploads,
                "max_file_bytes": max_file_bytes or 0,
                "max_user_bytes": max_user_bytes or 0,
                "content_types": content_types or [],
            },
        )
        return _parse.storage_access(data)

    def _object(
        self, data: dict[str, Any], download_url: Optional[str] = None
    ) -> StorageObject:
        url = self.public_url(data["id"]) if data.get("public") else None
        return _parse.storage_object(data, download_url, url)

    def _send(
        self, method: str, path: str, *, body: Optional[Any] = None
    ) -> tuple[Any, dict[str, Any]]:
        return self._transport.send_as(
            self._credentials(), method, self._path + path, body=body
        )


def _name_of(file: IO[bytes]) -> Optional[str]:
    name = getattr(file, "name", None)
    return os.path.basename(name) if isinstance(name, str) else None


def _sized(file: IO[bytes]) -> tuple[Union[bytes, IO[bytes]], int]:
    """The file and how many bytes remain from its current position.

    The API needs the size before the upload starts, and object storage needs
    a Content-Length. A seekable file is measured and streamed; anything else
    is read into memory, because there is no other way to learn its size.
    """
    try:
        start = file.tell()
        end = file.seek(0, io.SEEK_END)
        file.seek(start)
        return file, end - start
    except (AttributeError, OSError, ValueError):
        content = file.read()
        return content, len(content)
