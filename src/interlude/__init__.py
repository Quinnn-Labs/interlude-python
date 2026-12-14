"""
Interlude Python SDK.

Official Python client library for the Interlude BaaS platform.
"""

from __future__ import annotations

from .account import AccountClient
from .client import DEFAULT_BASE_URL, Client, EndUserAuth, UserScope
from .errors import ClientError, InterludeError
from .models import (
    Account,
    EndUser,
    Filter,
    Page,
    Row,
    StorageAccess,
    StorageObject,
    Summary,
    SummaryGroup,
)
from .storage import StorageClient
from .emails import EmailsResource
from .orgs import Org, OrgInvite, OrgMember, OrgsResource
from .realtime import RowChange
from .table import Access, ColumnSpec, TableClient
from .schedules import Schedule, ScheduleRun, SchedulesResource
from .webhooks import Webhook, WebhookDelivery, WebhooksResource, verify_webhook

__version__ = "0.12.0"

__all__ = [
    "Access",
    "Account",
    "AccountClient",
    "Client",
    "ClientError",
    "ColumnSpec",
    "DEFAULT_BASE_URL",
    "EmailsResource",
    "EndUser",
    "EndUserAuth",
    "Filter",
    "InterludeError",
    "Org",
    "OrgInvite",
    "OrgMember",
    "OrgsResource",
    "Page",
    "Row",
    "RowChange",
    "StorageClient",
    "StorageAccess",
    "StorageObject",
    "Summary",
    "SummaryGroup",
    "TableClient",
    "UserScope",
    "Schedule",
    "ScheduleRun",
    "SchedulesResource",
    "Webhook",
    "WebhookDelivery",
    "WebhooksResource",
    "verify_webhook",
]
