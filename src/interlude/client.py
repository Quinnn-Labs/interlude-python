"""The Interlude client."""

from __future__ import annotations

import re
from typing import Any, Optional

import httpx

from . import _parse
from ._http import Credentials, StaticToken, Transport, segment
from .account import AccountClient
from .errors import InterludeError
from .models import (
    APIKeyMetadata,
    CreateAPIKeyRequest,
    CreateAPIKeyResponse,
    CreateProjectRequest,
    EndUser,
    Project,
    RotateAPIKeyResponse,
)
from .storage import StorageClient
from .emails import EmailsResource
from .orgs import OrgsResource
from .schedules import SchedulesResource
from .webhooks import WebhooksResource
from .table import TableClient

DEFAULT_BASE_URL = "https://api.useinterlude.com"

# Key prefixes, used only to recognise a credential passed in the wrong place
# and say so. Only the server can tell whether a key is valid.
API_KEY_PREFIX = "il_sk_"
PUBLISHABLE_KEY_PREFIX = "il_pk_"


class Client:
    """The Interlude client for servers, scripts and CLIs.

    Credentials
    -----------
    Interlude has several credentials, and each reaches different routes.
    Pass the ones your code needs:

    * ``api_key`` (``il_sk_...``): the **secret project key**. Your server
      acting as the project: ``client.table()`` and ``client.storage``. Keep
      it out of anything that ships to a browser or phone.
    * ``publishable_key`` (``il_pk_...``): names the project and authorises
      nothing on its own. Needed to act as one of your app's users
      (:meth:`as_user`) and to check their tokens (``client.auth``).
    * ``access_token``: an **Interlude account** JWT, for managing projects
      and API keys. Or call ``client.account.sign_in()`` instead, which also
      keeps the token fresh.
    * ``project_id``: which project ``table()``, ``storage`` and ``auth``
      act on. Not a secret.

    Missing configuration is reported when a feature is used, not here, so a
    client built for one job does not need the credentials of another.

    Usage::

        client = Client(project_id="proj_123", api_key=os.environ["INTERLUDE_API_KEY"])
        todo = client.table("todos").insert({"title": "Ship it"})

    The client is safe to share between threads. Use it as a context manager,
    or call :meth:`close`, to release its connections.
    """

    def __init__(
        self,
        access_token: Optional[str] = None,
        *,
        api_key: Optional[str] = None,
        publishable_key: Optional[str] = None,
        project_id: Optional[str] = None,
        base_url: str = DEFAULT_BASE_URL,
        http_client: Optional[httpx.Client] = None,
        timeout: float = 30.0,
    ) -> None:
        _check_credential_types(access_token, api_key, publishable_key)

        self._owns_http = http_client is None
        self._transport = Transport(base_url, http_client or httpx.Client(timeout=timeout))
        self._api_key = api_key
        self._publishable_key = publishable_key
        self._project_id = project_id

        #: The Interlude account: sign-in, and the token for projects and keys.
        self.account = AccountClient(self._transport, access_token)
        #: Projects owned by the account. Needs an account credential.
        self.projects = _ProjectsResource(self)
        #: A project's API keys. Needs an account credential.
        self.api_keys = _APIKeysResource(self)

    # -- data plane --------------------------------------------------------

    def table(self, name: str) -> TableClient:
        """A table's rows, as your server.

        Sent with the API key when there is one, otherwise with the account
        credential. With neither, only the publishable key is sent, which
        reaches tables marked public and nothing else.

        To act as one of your app's users, within the table's access rules,
        use :meth:`as_user` instead.
        """
        return TableClient(
            self._transport, self._server_credentials, self._require_project_id("table()"), name
        )

    def list_tables(self) -> list[dict[str, Any]]:
        """The project's tables: ``name`` and ``row_estimate`` (absent until
        the table is first analysed). Needs the API key or an account session."""
        project_id = self._require_project_id("list_tables()")
        data, _ = self._transport.send_as(self._server_credentials(), "GET", f"/projects/{segment(project_id)}/tables")
        return [{"name": t["name"], "row_estimate": t.get("row_estimate")} for t in data or []]

    @property
    def storage(self) -> StorageClient:
        """The project's files. Needs the API key or an account credential."""
        return StorageClient(
            self._transport, self._server_credentials, self._require_project_id("storage")
        )

    @property
    def emails(self) -> EmailsResource:
        """Email to the project's verified users. Needs the API key."""
        return EmailsResource(self._transport, self._server_credentials, self._require_project_id("emails"))

    @property
    def orgs(self) -> OrgsResource:
        """Organizations, as the project: every one of them. To act as one of
        your app's users, use ``as_user(token).orgs``."""
        return OrgsResource(self._transport, self._server_credentials, self._require_project_id("orgs"))

    @property
    def webhooks(self) -> WebhooksResource:
        """The project's webhooks. Needs the project owner's account session
        (``client.account.sign_in``)."""
        return WebhooksResource(
            self._transport, self._account_credentials, self._require_project_id("webhooks")
        )

    @property
    def schedules(self) -> SchedulesResource:
        """The project's scheduled jobs. Needs the project owner's account
        session (``client.account.sign_in``)."""
        return SchedulesResource(
            self._transport, self._account_credentials, self._require_project_id("schedules")
        )

    # -- end users ---------------------------------------------------------

    @property
    def auth(self) -> "EndUserAuth":
        """Your app's users: check who an access token belongs to."""
        return EndUserAuth(self)

    def as_user(self, access_token: Optional[str]) -> "UserScope":
        """Acts as one of your app's users, with the access token they sent
        your server (or the request's whole ``Authorization`` header).

        Requests carry their token and the publishable key, never the API
        key, so the table's access rules apply exactly as they would to that
        user's own app. Use this rather than the API key whenever a request is
        made on a user's behalf.
        """
        if not _bare_token(access_token):
            raise InterludeError("access_token_required", "an end-user access token is required", 0)
        return UserScope(self, access_token)

    # -- lifecycle ---------------------------------------------------------

    def close(self) -> None:
        """Closes the HTTP connections, unless an ``http_client`` was passed
        in, in which case its owner closes it."""
        if self._owns_http:
            self._transport.http.close()

    def __enter__(self) -> "Client":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # -- internals ---------------------------------------------------------

    def _server_credentials(self) -> Credentials:
        """Who a server-side data request is, in order: the API key, then the
        account, then the publishable key alone (anonymous).

        The publishable key is never sent with the API key or an account
        token. The API reads a publishable key with no end-user token as an
        anonymous caller, so sending it alongside would quietly drop a server
        to anonymous.
        """
        if self._api_key:
            return Credentials(api_key=self._api_key)
        if self.account.signed_in:
            return Credentials(tokens=self.account)
        return Credentials(publishable_key=self._publishable_key)

    def _account_credentials(self) -> Credentials:
        self.account._require_token()
        return Credentials(tokens=self.account)

    def _require_project_id(self, feature: str) -> str:
        if not self._project_id:
            raise InterludeError(
                "project_id_required",
                f"Client(project_id=...) is required to use {feature}",
                0,
            )
        return self._project_id

    def _require_publishable_key(self, feature: str) -> str:
        if not self._publishable_key:
            raise InterludeError(
                "publishable_key_required",
                f"Client(publishable_key=...) is required to use {feature}; "
                "find it on your project's API keys page",
                0,
            )
        return self._publishable_key


_BEARER = re.compile(r"^\s*bearer(\s+|$)", re.IGNORECASE)


def _bare_token(credential: Optional[str]) -> str:
    """A token from either the token itself or an ``Authorization`` header."""
    return _BEARER.sub("", credential or "").strip()


class EndUserAuth:
    """Your app's users, as seen from your server."""

    def __init__(self, client: Client) -> None:
        self._client = client

    def get_user(self, access_token: Optional[str]) -> EndUser:
        """The user an access token belongs to.

        This is how your server learns who sent a request: the app sends its
        user's token, and this asks Interlude whether the token is valid and
        whose it is. Pass the token, or the request's whole ``Authorization``
        header; ``Bearer`` is stripped. An invalid or expired token raises
        :class:`InterludeError` with ``status_code`` 401.
        """
        client = self._client
        project_id = client._require_project_id("auth")
        publishable_key = client._require_publishable_key("auth")
        access_token = _bare_token(access_token)
        if not access_token:
            raise InterludeError("access_token_required", "an end-user access token is required", 0)
        data, _ = client._transport.send(
            "GET",
            f"/projects/{segment(project_id)}/auth/me",
            token=access_token,
            publishable_key=publishable_key,
        )
        return _parse.end_user(data)


class UserScope:
    """The data plane as one of your app's users. From :meth:`Client.as_user`."""

    def __init__(self, client: Client, access_token: Optional[str]) -> None:
        self._client = client
        self._access_token = _bare_token(access_token)

    def table(self, name: str) -> TableClient:
        """A table's rows, as this user, within the table's access rules."""
        client = self._client
        project_id = client._require_project_id("table()")
        credentials = Credentials(
            publishable_key=client._require_publishable_key("as_user()"),
            # Not renewable: the token is the user's, and so is its refresh.
            tokens=StaticToken(self._access_token),
        )
        return TableClient(client._transport, lambda: credentials, project_id, name)

    @property
    def orgs(self) -> OrgsResource:
        """Organizations, as this user: their own, within their roles."""
        client = self._client
        credentials = Credentials(
            publishable_key=client._require_publishable_key("as_user()"),
            tokens=StaticToken(self._access_token),
        )
        return OrgsResource(client._transport, lambda: credentials, client._require_project_id("orgs"))

    def get_user(self) -> EndUser:
        """Who this user is. Raises with ``status_code`` 401 if the token is
        not valid."""
        return self._client.auth.get_user(self._access_token)


class _ProjectsResource:
    """Project management operations. Needs an account credential."""

    def __init__(self, client: Client) -> None:
        self._client = client

    def _send(self, method: str, path: str, body: Optional[Any] = None) -> Any:
        data, _ = self._client._transport.send_as(
            self._client._account_credentials(), method, path, body=body
        )
        return data

    def create(self, req: CreateProjectRequest) -> Project:
        """Create a new project."""
        data = self._send(
            "POST", "/projects", {"name": req.name, "slug": req.slug, "region": req.region}
        )
        return _parse.project(data)

    def list(self) -> list[Project]:
        """List all projects for the signed-in account."""
        return [_parse.project(p) for p in self._send("GET", "/projects") or []]

    def get(self, project_id: str) -> Project:
        """Get a project by ID."""
        return _parse.project(self._send("GET", f"/projects/{segment(project_id)}"))

    def delete(self, project_id: str) -> None:
        """Delete a project by ID."""
        self._send("DELETE", f"/projects/{segment(project_id)}")


class _APIKeysResource:
    """API key management operations. Needs an account credential."""

    def __init__(self, client: Client) -> None:
        self._client = client

    def _send(self, method: str, path: str, body: Optional[Any] = None) -> Any:
        data, _ = self._client._transport.send_as(
            self._client._account_credentials(), method, path, body=body
        )
        return data

    @staticmethod
    def _path(project_id: str, key_id: Optional[str] = None) -> str:
        path = f"/projects/{segment(project_id)}/api-keys"
        return f"{path}/{segment(key_id)}" if key_id else path

    def create(self, project_id: str, req: CreateAPIKeyRequest) -> CreateAPIKeyResponse:
        """Create a new API key. The raw key is returned only this once."""
        data = self._send("POST", self._path(project_id), {"name": req.name, "role": req.role})
        return CreateAPIKeyResponse(
            id=data["id"],
            name=data["name"],
            role=data["role"],
            key=data["key"],
            created_at=_parse.parse_datetime(data["created_at"]),
        )

    def list(self, project_id: str) -> list[APIKeyMetadata]:
        """List all API keys for the given project."""
        return [_parse.api_key_metadata(k) for k in self._send("GET", self._path(project_id)) or []]

    def get(self, project_id: str, key_id: str) -> APIKeyMetadata:
        """Get an API key by ID within the given project."""
        return _parse.api_key_metadata(self._send("GET", self._path(project_id, key_id)))

    def revoke(self, project_id: str, key_id: str) -> None:
        """Revoke an API key by ID within the given project."""
        self._send("DELETE", self._path(project_id, key_id))

    def rotate(self, project_id: str, key_id: str) -> RotateAPIKeyResponse:
        """Rotate an API key. The new raw key is returned only this once."""
        data = self._send("POST", f"{self._path(project_id, key_id)}/rotate")
        return RotateAPIKeyResponse(
            id=data["id"],
            name=data["name"],
            role=data["role"],
            key=data["key"],
            created_at=_parse.parse_datetime(data["created_at"]),
        )


def _check_credential_types(
    access_token: Optional[str], api_key: Optional[str], publishable_key: Optional[str]
) -> None:
    """Refuses a key passed where a different credential belongs.

    Each mistake fails later as an opaque 401, or worse, works with the wrong
    authority, so it is caught here with an explanation.
    """
    if access_token and access_token.startswith(API_KEY_PREFIX):
        raise ValueError(
            "interlude: a project API key was passed as access_token; pass it "
            "as api_key=... instead. access_token is an Interlude account "
            "token, for managing projects and API keys"
        )
    if access_token and access_token.startswith(PUBLISHABLE_KEY_PREFIX):
        raise ValueError(
            "interlude: a publishable key was passed as access_token; pass it "
            "as publishable_key=... instead"
        )
    if api_key and api_key.startswith(PUBLISHABLE_KEY_PREFIX):
        raise ValueError(
            "interlude: a publishable key was passed as api_key; pass it as "
            "publishable_key=... instead. api_key is the secret key (il_sk_...)"
        )
    if publishable_key and publishable_key.startswith(API_KEY_PREFIX):
        raise ValueError(
            "interlude: the secret API key was passed as publishable_key; pass "
            "it as api_key=... instead, and keep it on your server"
        )
