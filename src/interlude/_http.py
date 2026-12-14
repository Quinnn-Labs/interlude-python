"""The one place the API's response envelope is unwrapped.

Every Interlude response is ``{"data": ..., "meta": ...}`` on success or
``{"error": {"code", "message", "details"}}`` on failure. Nothing outside
this module needs to know that.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional, Protocol
from urllib.parse import quote

import httpx

from .errors import InterludeError


def segment(value: str) -> str:
    """One path segment, encoded.

    Table names, row IDs and object IDs come from the caller. An unencoded
    ``/``, ``?``, ``#`` or ``../`` in one would send the request, credentials
    and all, to a different endpoint than the method names.
    """
    return quote(value, safe="")


class TokenSource(Protocol):
    """Where a request's bearer token comes from, and how to renew it."""

    def get(self) -> Optional[str]:
        """The token to send, renewed first if it is about to expire."""
        ...

    def renew(self, rejected: str) -> Optional[str]:
        """Called after the API refused ``rejected``. Returns the token to
        retry with, or ``None`` when there is nothing better to offer."""
        ...


class StaticToken:
    """A token the caller supplied and the SDK cannot renew."""

    def __init__(self, token: str) -> None:
        self._token = token

    def get(self) -> Optional[str]:
        return self._token

    def renew(self, rejected: str) -> Optional[str]:
        return None


@dataclass(frozen=True)
class Credentials:
    """What one request authenticates with. Each field is its own header:

    * ``api_key``: ``X-API-Key``, the secret project key.
    * ``publishable_key``: ``X-Publishable-Key``, which names the project and
      authorises nothing on its own.
    * ``tokens``: ``Authorization: Bearer``, an account or end-user JWT.
    """

    api_key: Optional[str] = None
    publishable_key: Optional[str] = None
    tokens: Optional[TokenSource] = None


class Transport:
    """Sends requests to the API and unwraps the envelope."""

    def __init__(self, base_url: str, http_client: httpx.Client) -> None:
        # Without trailing slashes, so base + "/auth" cannot become "//auth",
        # which the API does not route.
        self.base_url = base_url.rstrip("/")
        self.http = http_client

    def send(
        self,
        method: str,
        path: str,
        *,
        token: Optional[str] = None,
        api_key: Optional[str] = None,
        publishable_key: Optional[str] = None,
        body: Optional[Any] = None,
        params: Optional[list[tuple[str, str]]] = None,
    ) -> tuple[Any, dict[str, Any]]:
        """Sends one request. Returns ``(data, meta)``."""
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if api_key:
            headers["X-API-Key"] = api_key
        if publishable_key:
            headers["X-Publishable-Key"] = publishable_key

        try:
            response = self.http.request(
                method,
                f"{self.base_url}{path}",
                headers=headers,
                json=body,
                params=params or None,
            )
        except httpx.TransportError as exc:
            raise InterludeError(
                "network_error",
                "could not reach the Interlude API; check your network "
                "connection and base_url",
                0,
            ) from exc

        if response.status_code >= 400:
            # A proxy in front of the API can answer with HTML or nothing at
            # all, so the error body is read defensively.
            error = _error_body(response)
            raise InterludeError(
                error.get("code") or "unknown_error",
                error.get("message")
                or f"request failed with status {response.status_code}",
                response.status_code,
                error.get("details"),
            )

        if response.status_code == 204:
            return None, {}

        try:
            payload = response.json()
        except ValueError as exc:
            raise InterludeError(
                "invalid_response",
                "the API answered with a body that is not JSON",
                response.status_code,
            ) from exc
        if not isinstance(payload, dict):
            return None, {}
        return payload.get("data"), payload.get("meta") or {}

    def send_as(
        self,
        credentials: Credentials,
        method: str,
        path: str,
        *,
        body: Optional[Any] = None,
        params: Optional[list[tuple[str, str]]] = None,
    ) -> tuple[Any, dict[str, Any]]:
        """Sends a request, and if the API refuses the bearer token, renews
        it and sends the request once more.

        A token can be revoked before its expiry, and the expiry is judged on
        this machine. The retry is safe for writes: a 401 comes from the API's
        middleware, before any handler ran. Exactly one retry, no loop.
        """
        tokens = credentials.tokens
        token = tokens.get() if tokens else None

        def attempt(bearer: Optional[str]) -> tuple[Any, dict[str, Any]]:
            return self.send(
                method,
                path,
                token=bearer,
                api_key=credentials.api_key,
                publishable_key=credentials.publishable_key,
                body=body,
                params=params,
            )

        try:
            return attempt(token)
        except InterludeError as exc:
            if exc.status_code != 401 or not token or tokens is None:
                raise
            renewed = tokens.renew(token)
            if not renewed or renewed == token:
                raise
            return attempt(renewed)


def _error_body(response: httpx.Response) -> dict[str, Any]:
    try:
        payload = response.json()
    except ValueError:
        return {}
    if not isinstance(payload, dict):
        return {}
    error = payload.get("error")
    return error if isinstance(error, dict) else {}
