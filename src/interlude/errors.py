"""The one exception type the SDK raises."""

from __future__ import annotations

from typing import Any, Optional


class InterludeError(Exception):
    """Raised for every failure: the API's, and the SDK's own refusals.

    ``status_code`` is the HTTP status when the API answered. It is ``0`` when
    the SDK refused to send a request it already knew could not succeed (for
    example ``project_id_required``), or when the API could not be reached
    (``network_error``).

    ``code`` is the API's own error code where one exists (``invalid_token``,
    ``row_count_mismatch``, ...), so callers branch on one vocabulary across
    the whole stack, and across the JavaScript, Python and Go SDKs.

    ``details`` holds the extra facts the API attaches to a few errors, as it
    sent them. For ``row_count_mismatch`` it is ``{"expected": n, "actual": m}``.
    ``None`` for every other error.
    """

    def __init__(
        self,
        code: str,
        message: str,
        status_code: int,
        details: Optional[Any] = None,
    ) -> None:
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details
        super().__init__(f"[{code}] {message}")


# The name 0.1.0 shipped. Kept so `except ClientError` in existing code still
# catches everything; new code should use InterludeError.
ClientError = InterludeError
