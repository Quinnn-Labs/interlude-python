"""The account plane: signing in to Interlude itself."""

from __future__ import annotations

import threading
import time
from typing import Any, Optional

from . import _parse
from ._http import Credentials, Transport
from .errors import InterludeError
from .models import Account

#: Renew this many seconds before the access token really expires, so a slow
#: request never races the token dying mid-flight.
REFRESH_SKEW_SECONDS = 60.0


class AccountClient:
    """Signs in to an Interlude account, and keeps its token fresh.

    For scripts, CLIs and provisioning jobs that manage projects and API keys.
    Not for your application's users; that is :meth:`Client.as_user`.

    A client starts with the ``access_token`` it was given, if any. That token
    is used as is and is never renewed. After :meth:`sign_in` the client holds
    a session instead: the access token is renewed shortly before it expires,
    and once more if the API refuses it. The session lives in memory only.

    Safe to share between threads. Concurrent callers that find the token
    expiring wait for one refresh rather than each starting their own. The
    server rotates refresh tokens on use, so two overlapping refreshes would
    revoke each other's token.
    """

    def __init__(self, transport: Transport, access_token: Optional[str]) -> None:
        self._transport = transport
        self._static_token = access_token
        self._lock = threading.Lock()
        self._access_token: Optional[str] = None
        self._refresh_token: Optional[str] = None
        # time.monotonic(), not the wall clock: a clock that jumps cannot
        # make a fresh token look expired or an expired one look fresh.
        self._expires_at = 0.0

    # -- sign-in -----------------------------------------------------------

    def sign_in(self, *, email: str, password: str) -> Account:
        """Signs in with email and password, and returns the account."""
        data, _ = self._transport.send(
            "POST", "/auth/login", body={"email": email, "password": password}
        )
        self._adopt(data)
        return self.me()

    def sign_up(
        self, *, email: str, password: str, display_name: Optional[str] = None
    ) -> Account:
        """Creates an account, signs in to it, and returns it."""
        body: dict[str, Any] = {"email": email, "password": password}
        if display_name is not None:
            body["display_name"] = display_name
        data, _ = self._transport.send("POST", "/auth/register", body=body)
        self._adopt(data)
        return self.me()

    def sign_out(self) -> None:
        """Ends the session here and on the server.

        The server call is best effort: the local session is gone whether or
        not it succeeds. A client built with ``access_token`` falls back to
        that token afterwards.
        """
        with self._lock:
            refresh_token = self._refresh_token
            self._clear()
        if refresh_token:
            try:
                self._transport.send(
                    "POST", "/auth/logout", body={"refresh_token": refresh_token}
                )
            except InterludeError:
                pass

    def me(self) -> Account:
        """The account the current token belongs to."""
        self._require_token()
        data, _ = self._transport.send_as(Credentials(tokens=self), "GET", "/auth/me")
        return _parse.account(data)

    @property
    def signed_in(self) -> bool:
        """Whether this client holds an account credential of either kind."""
        with self._lock:
            return bool(self._refresh_token or self._static_token)

    # -- TokenSource -------------------------------------------------------

    def get(self) -> Optional[str]:
        """The account access token, renewed first if it is about to expire."""
        with self._lock:
            if self._refresh_token is None:
                return self._static_token
            if time.monotonic() < self._expires_at - REFRESH_SKEW_SECONDS:
                return self._access_token
            self._refresh_locked()
            return self._access_token

    def renew(self, rejected: str) -> Optional[str]:
        """Renews the session after the API refused ``rejected``.

        Another thread may already have renewed it; refreshing again would
        rotate a perfectly good new pair for nothing.
        """
        with self._lock:
            if self._refresh_token is None:
                return None
            if self._access_token == rejected:
                self._refresh_locked()
            return self._access_token

    # -- internals ---------------------------------------------------------

    def _require_token(self) -> None:
        if not self.signed_in:
            raise InterludeError(
                "access_token_required",
                "this call needs an Interlude account: pass access_token to "
                "Client(), or call client.account.sign_in() first",
                0,
            )

    def _refresh_locked(self) -> None:
        """Exchanges the refresh token for a new pair. Caller holds the lock.

        Only a refresh token the server actually refused ends the session. A
        network failure or a 5xx says nothing about the token, so it is
        raised and the session stands for the next attempt.
        """
        try:
            data, _ = self._transport.send(
                "POST", "/auth/refresh", body={"refresh_token": self._refresh_token}
            )
        except InterludeError as exc:
            if exc.status_code in (401, 403):
                self._clear()
            raise
        self._adopt_locked(data)

    def _adopt(self, data: dict[str, Any]) -> None:
        with self._lock:
            self._adopt_locked(data)

    def _adopt_locked(self, data: dict[str, Any]) -> None:
        self._access_token = data["access_token"]
        self._refresh_token = data["refresh_token"]
        self._expires_at = time.monotonic() + float(data["expires_in"])

    def _clear(self) -> None:
        self._access_token = None
        self._refresh_token = None
        self._expires_at = 0.0
