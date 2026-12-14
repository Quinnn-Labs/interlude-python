"""Turning API JSON into models."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Optional

from .models import Account, APIKeyMetadata, EndUser, Project, StorageAccess, StorageObject

# The API is written in Go, which emits RFC 3339 with up to nine fractional
# digits ("...T10:00:00.123456789Z"). datetime.fromisoformat accepts at most
# six before Python 3.11, and no "Z" before 3.11 either.
_FRACTION = re.compile(r"\.(\d{6})\d+")


def parse_datetime(value: str) -> datetime:
    """Parses an RFC 3339 timestamp from the API."""
    normalized = _FRACTION.sub(r".\1", value.replace("Z", "+00:00"))
    return datetime.fromisoformat(normalized)


def optional_datetime(value: Optional[str]) -> Optional[datetime]:
    return parse_datetime(value) if value else None


def project(data: dict[str, Any]) -> Project:
    return Project(
        id=data["id"],
        name=data["name"],
        slug=data["slug"],
        region=data["region"],
        created_at=parse_datetime(data["created_at"]),
        updated_at=parse_datetime(data["updated_at"]),
    )


def api_key_metadata(data: dict[str, Any]) -> APIKeyMetadata:
    return APIKeyMetadata(
        id=data["id"],
        display_id=data["display_id"],
        name=data["name"],
        role=data["role"],
        created_at=parse_datetime(data["created_at"]),
        updated_at=parse_datetime(data["updated_at"]),
        last_used_at=optional_datetime(data.get("last_used_at")),
        revoked_at=optional_datetime(data.get("revoked_at")),
    )


def account(data: dict[str, Any]) -> Account:
    return Account(
        account_id=data["account_id"],
        email=data.get("email"),
        display_name=data.get("display_name"),
        avatar_url=data.get("avatar_url"),
    )


def end_user(data: dict[str, Any]) -> EndUser:
    return EndUser(
        id=data["id"],
        project_id=data["project_id"],
        email=data.get("email"),
        display_name=data.get("display_name"),
        avatar_url=data.get("avatar_url"),
        email_verified=bool(data.get("email_verified")),
        last_sign_in_at=optional_datetime(data.get("last_sign_in_at")),
        created_at=parse_datetime(data["created_at"]),
    )


def storage_object(
    data: dict[str, Any],
    download_url: Optional[str] = None,
    public_url: Optional[str] = None,
) -> StorageObject:
    return StorageObject(
        id=data["id"],
        project_id=data["project_id"],
        provider=data["provider"],
        file_name=data["file_name"],
        content_type=data["content_type"],
        size_bytes=data["size_bytes"],
        created_at=parse_datetime(data["created_at"]),
        download_url=download_url,
        public=bool(data.get("public", False)),
        end_user_id=data.get("end_user_id"),
        url=public_url,
    )


def storage_access(data: dict[str, Any]) -> StorageAccess:
    return StorageAccess(
        end_user_uploads=bool(data["end_user_uploads"]),
        max_file_bytes=data.get("max_file_bytes", 0),
        max_user_bytes=data.get("max_user_bytes", 0),
        content_types=list(data.get("content_types") or []),
    )
