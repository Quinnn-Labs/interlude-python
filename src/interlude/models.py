"""Data models for the Interlude API."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal, Optional, Union

from .errors import ClientError, InterludeError

__all__ = [
    "Account",
    "APIKeyMetadata",
    "ClientError",
    "CreateAPIKeyRequest",
    "CreateAPIKeyResponse",
    "CreateProjectRequest",
    "EndUser",
    "Filter",
    "FilterOp",
    "InterludeError",
    "Measure",
    "Page",
    "Project",
    "RotateAPIKeyResponse",
    "Row",
    "StorageAccess",
    "StorageObject",
    "Summary",
    "SummaryGroup",
]

# ---------------------------------------------------------------------------
# Control plane: projects and API keys
# ---------------------------------------------------------------------------


@dataclass
class Project:
    """Represents an Interlude project."""

    id: str
    name: str
    slug: str
    region: str
    created_at: datetime
    updated_at: datetime


@dataclass
class CreateProjectRequest:
    """Payload for creating a project."""

    name: str
    slug: str
    region: str = "eu-nuremberg-1"


@dataclass
class APIKeyMetadata:
    """Safe representation of an API key (no raw key)."""

    id: str
    display_id: str
    name: str
    role: str
    created_at: datetime
    updated_at: datetime
    last_used_at: Optional[datetime] = None
    revoked_at: Optional[datetime] = None


@dataclass
class CreateAPIKeyRequest:
    """Payload for creating an API key."""

    name: str
    role: str


@dataclass
class CreateAPIKeyResponse:
    """Response for a successful key creation."""

    id: str
    name: str
    role: str
    key: str
    created_at: datetime


@dataclass
class RotateAPIKeyResponse:
    """Response for a successful key rotation."""

    id: str
    name: str
    role: str
    key: str
    created_at: datetime


# ---------------------------------------------------------------------------
# Identities
# ---------------------------------------------------------------------------


@dataclass
class Account:
    """An Interlude account: the person who owns projects."""

    account_id: str
    email: Optional[str] = None
    display_name: Optional[str] = None
    avatar_url: Optional[str] = None


@dataclass
class EndUser:
    """A user of *your* application, from one project's user pool.

    Distinct from :class:`Account`. An end user exists only inside one
    project and has no access to Interlude itself.
    """

    id: str
    project_id: str
    email: Optional[str]
    display_name: Optional[str]
    avatar_url: Optional[str]
    email_verified: bool
    last_sign_in_at: Optional[datetime]
    created_at: datetime


# ---------------------------------------------------------------------------
# Data plane: rows
# ---------------------------------------------------------------------------

#: A row: free-form, since tables are developer-defined.
Row = dict[str, Any]

FilterOp = Literal["eq", "neq", "gt", "gte", "lt", "lte", "contains", "is"]
Measure = Literal["count", "sum", "avg", "min", "max"]


@dataclass(frozen=True)
class Filter:
    """One condition on a column. Every filter in a list must hold (AND).

    * ``eq``, ``neq``, ``gt``, ``gte``, ``lt``, ``lte``: compare with
      ``value``, which the server converts to the column's type (``gt`` to
      ``lte`` are not available on boolean, uuid or jsonb columns).
    * ``contains``: case-insensitive substring match, text columns only.
    * ``is``: ``value`` is ``"null"`` or ``"not_null"``.

    Filters only narrow what the table's access rules already let the caller
    read. A plain ``(column, op, value)`` tuple is accepted wherever a Filter
    is.
    """

    column: str
    op: FilterOp
    value: Union[str, int, float, bool]


FilterLike = Union[Filter, tuple[str, str, Union[str, int, float, bool]]]


@dataclass
class Page:
    """One page of rows, and whether another follows.

    There is no total count by design; ask for the next page with ``offset``
    until ``has_more`` is false.
    """

    rows: list[Row]
    has_more: bool


@dataclass
class SummaryGroup:
    """One result of a summary. ``key`` is ``None`` when ungrouped."""

    key: Any
    value: Union[int, float, str, None]


@dataclass
class Summary:
    """The result of ``table.summarize()``.

    One group when ungrouped; one per value of ``group_by`` otherwise, largest
    first. ``truncated`` is true when there were more than 50 groups.
    """

    groups: list[SummaryGroup] = field(default_factory=list)
    truncated: bool = False


# ---------------------------------------------------------------------------
# Data plane: storage
# ---------------------------------------------------------------------------


@dataclass
class StorageObject:
    """A stored file's metadata. ``download_url`` is set only by
    ``storage.get()``: a presigned link that expires. ``url`` is set only for
    a public file: its permanent link, which anyone can open."""

    id: str
    project_id: str
    provider: str
    file_name: str
    content_type: str
    size_bytes: int
    created_at: datetime
    download_url: Optional[str] = None
    public: bool = False
    #: The end user who uploaded it, or None when a server or the console did.
    end_user_id: Optional[str] = None
    url: Optional[str] = None


@dataclass
class StorageAccess:
    """What a project lets its end users upload. With ``end_user_uploads``
    off they may not upload at all, which is the default."""

    end_user_uploads: bool
    max_file_bytes: int = 0
    max_user_bytes: int = 0
    content_types: list[str] = field(default_factory=list)
