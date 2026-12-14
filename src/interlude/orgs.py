"""Organizations for your app's users (ADR-0044)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Optional

from ._http import Credentials, Transport, segment

__all__ = ["Org", "OrgInvite", "OrgMember", "OrgsResource"]


@dataclass
class Org:
    id: str
    name: str
    role: Optional[str]
    """The user's own role (``owner``, ``admin``, ``member``). ``None`` for the
    project, acting with the API key."""
    created_at: str
    updated_at: str

    @classmethod
    def _from(cls, d: dict[str, Any]) -> "Org":
        return cls(id=d["id"], name=d["name"], role=d.get("role"), created_at=d["created_at"], updated_at=d["updated_at"])


@dataclass
class OrgMember:
    user_id: str
    role: str
    email: Optional[str]
    display_name: Optional[str]
    joined_at: str


@dataclass
class OrgInvite:
    id: str
    org_id: str
    role: str
    created_at: str
    expires_at: str
    org_name: Optional[str] = None
    """Set on the invitee's own list (:meth:`OrgsResource.my_invites`)."""
    email: Optional[str] = None
    """Set on the organization's list (:meth:`OrgsResource.invites`)."""

    @classmethod
    def _from(cls, d: dict[str, Any]) -> "OrgInvite":
        return cls(
            id=d["id"], org_id=d["org_id"], role=d["role"], created_at=d["created_at"],
            expires_at=d["expires_at"], org_name=d.get("org_name"), email=d.get("email"),
        )


class OrgsResource:
    """Organizations: ``client.orgs`` acts as the project (API key) and sees
    every organization; ``client.as_user(token).orgs`` acts as one of your
    app's users, who sees their own and changes what their role allows."""

    def __init__(self, transport: Transport, credentials: Callable[[], Credentials], project_id: str) -> None:
        self._transport = transport
        self._credentials = credentials
        self._base = f"/projects/{segment(project_id)}"

    def create(self, name: str, *, owner_id: Optional[str] = None) -> Org:
        """Creates an organization. As a user, they own it; as the project,
        ``owner_id`` names the end user who will."""
        body: dict[str, Any] = {"name": name}
        if owner_id:
            body["owner_id"] = owner_id
        return Org._from(self._send("POST", "/orgs", body))

    def list(self) -> list[Org]:
        return [Org._from(d) for d in self._send("GET", "/orgs") or []]

    def get(self, id: str) -> Org:
        return Org._from(self._send("GET", f"/orgs/{segment(id)}"))

    def rename(self, id: str, name: str) -> Org:
        return Org._from(self._send("PATCH", f"/orgs/{segment(id)}", {"name": name}))

    def delete(self, id: str) -> None:
        """Owners only. Rows in your tables that name it stay."""
        self._send("DELETE", f"/orgs/{segment(id)}")

    def members(self, id: str) -> list[OrgMember]:
        return [OrgMember(**d) for d in self._send("GET", f"/orgs/{segment(id)}/members") or []]

    def set_role(self, id: str, user_id: str, role: str) -> None:
        self._send("PATCH", f"/orgs/{segment(id)}/members/{segment(user_id)}", {"role": role})

    def remove_member(self, id: str, user_id: str) -> None:
        """Removes a member; a user removing themselves leaves."""
        self._send("DELETE", f"/orgs/{segment(id)}/members/{segment(user_id)}")

    def invite(self, id: str, email: str, role: str = "member") -> OrgInvite:
        """Invites an address. Interlude sends no email: tell them yourself.
        Once they sign in with that address, verified, it is theirs to accept."""
        return OrgInvite._from(self._send("POST", f"/orgs/{segment(id)}/invites", {"email": email, "role": role}))

    def invites(self, id: str) -> list[OrgInvite]:
        return [OrgInvite._from(d) for d in self._send("GET", f"/orgs/{segment(id)}/invites") or []]

    def revoke_invite(self, id: str, invite_id: str) -> None:
        self._send("DELETE", f"/orgs/{segment(id)}/invites/{segment(invite_id)}")

    def my_invites(self) -> list[OrgInvite]:
        """The user's pending invites, addressed to their verified email."""
        return [OrgInvite._from(d) for d in self._send("GET", "/org-invites") or []]

    def accept_invite(self, invite_id: str) -> Org:
        return Org._from(self._send("POST", f"/org-invites/{segment(invite_id)}/accept"))

    def decline_invite(self, invite_id: str) -> None:
        self._send("DELETE", f"/org-invites/{segment(invite_id)}")

    def _send(self, method: str, path: str, body: Optional[Any] = None) -> Any:
        data, _ = self._transport.send_as(self._credentials(), method, self._base + path, body=body)
        return data
