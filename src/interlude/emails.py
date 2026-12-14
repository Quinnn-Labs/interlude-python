"""Email to your project's own users (ADR-0046)."""

from __future__ import annotations

from typing import Any, Callable, Optional

from ._http import Credentials, Transport, segment

__all__ = ["EmailsResource"]


class EmailsResource:
    """``client.emails``: send to one of your project's users who has
    verified their address. Needs the API key. Each send counts against your
    plan's monthly allowance; verification and reset codes do not."""

    def __init__(self, transport: Transport, credentials: Callable[[], Credentials], project_id: str) -> None:
        self._transport = transport
        self._credentials = credentials
        self._path = f"/projects/{segment(project_id)}/emails"

    def send(
        self,
        *,
        subject: str,
        to_user_id: Optional[str] = None,
        to: Optional[str] = None,
        html: Optional[str] = None,
        text: Optional[str] = None,
        reply_to: Optional[str] = None,
    ) -> dict[str, Any]:
        """Sends one email and returns ``{"to_user_id", "to", "sent_at"}``.

        .. code-block:: python

            client.emails.send(to_user_id=order["user_id"], subject="Your order shipped",
                               html=f"<p>Order {order['id']} is on its way.</p>")
        """
        body = {k: v for k, v in {
            "to_user_id": to_user_id, "to": to, "subject": subject,
            "html": html, "text": text, "reply_to": reply_to,
        }.items() if v is not None}
        data, _ = self._transport.send_as(self._credentials(), "POST", self._path, body=body)
        return data
