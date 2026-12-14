"""The data plane: a table's rows."""

from __future__ import annotations

from typing import Any, Callable, Iterable, Iterator, Literal, Mapping, Optional, Union

from ._http import Credentials, Transport, segment
from .errors import InterludeError
from .models import Filter, FilterLike, Measure, Page, Row, Summary, SummaryGroup
from .realtime import RowChange, normalize_events, stream_changes


Access = Literal["owner", "owner_or_manager", "org", "org_admin", "public", "none"]
"""Who an access rule lets through. See :meth:`TableClient.set_access`."""

ColumnSpec = Union[str, Mapping[str, Any]]
"""A column for :meth:`TableClient.create`: its type (``"text"``), or a dict
with ``type`` and any of ``nullable``, ``unique`` and ``default``."""


class TableClient:
    """Reads and writes one table's rows.

    Get one from ``client.table(name)`` (as your server, with the API key) or
    ``client.as_user(token).table(name)`` (as one of your app's users, within
    the table's access rules).
    """

    def __init__(
        self,
        transport: Transport,
        credentials: Callable[[], Credentials],
        project_id: str,
        name: str,
    ) -> None:
        self._transport = transport
        self._credentials = credentials
        self._name = name
        self._tables = f"/projects/{segment(project_id)}/tables"
        self._path = f"{self._tables}/{segment(name)}/rows"

    def create(self, columns: Optional[Mapping[str, ColumnSpec]] = None) -> list[str]:
        """Creates this table and any of ``columns`` it lacks. What already
        exists is left as it is, so a setup script can run any number of
        times. Needs the API key. Returns the columns added this time.

        .. code-block:: python

            client.table("events").create({
                "title": {"type": "text", "nullable": False},
                "slug": {"type": "text", "nullable": False, "unique": True},
                "venue": "text",
            })

        A column is its type, or a dict with ``type`` and any of
        ``nullable`` (default True), ``unique`` and ``default``.
        """
        self._ignoring("table_already_exists", self._tables, {"name": self._name})
        added = []
        for name, spec in (columns or {}).items():
            column = {"type": spec} if isinstance(spec, str) else dict(spec)
            if "default" in column and column["default"] is not None:
                column["default"] = _format_value(column["default"])
            body = {"name": name, **{k: v for k, v in column.items() if v is not None}}
            if self._ignoring("column_already_exists", f"{self._tables}/{segment(self._name)}/columns", body):
                added.append(name)
        return added

    def set_access(
        self,
        *,
        select: Access,
        insert: Access,
        update: Access,
        delete: Access,
        owner_column: Optional[str] = None,
        manager_column: Optional[str] = None,
        org_column: Optional[str] = None,
    ) -> None:
        """Sets which rows your app's users may read and write. A new table
        lets them do nothing until this is set. Needs the project owner's
        account session (``client.account.sign_in``), not the API key.

        Each rule is ``"owner"`` (rows whose ``owner_column`` is the user's
        id), ``"owner_or_manager"`` (``select`` and ``delete`` only: also rows
        whose ``manager_column`` is the user's id), ``"org"`` (members of the
        organization in ``org_column``), ``"org_admin"`` (its owners and
        admins), ``"public"`` (``select``
        only: anyone) or ``"none"``.
        """
        self._transport.send_as(
            self._credentials(),
            "PUT",
            f"{self._tables}/{segment(self._name)}/access",
            body={
                "owner_column": owner_column or "",
                "manager_column": manager_column or "",
                "org_column": org_column or "",
                "select": select,
                "insert": insert,
                "update": update,
                "delete": delete,
            },
        )

    def columns(self) -> list[dict[str, Any]]:
        """This table's columns (``name``, ``type``, ``nullable``, ``default``,
        ``unique``, ``primary_key``). Needs the API key or the owner's session."""
        data, _ = self._transport.send_as(
            self._credentials(), "GET", f"{self._tables}/{segment(self._name)}/columns"
        )
        return list(data or [])

    def set_realtime(self, enabled: bool) -> None:
        """Turns realtime on or off for this table. Until it is on,
        :meth:`changes` fails with ``realtime_not_enabled``. Needs the
        project owner's account session, like :meth:`set_access`."""
        self._transport.send_as(
            self._credentials(),
            "PUT",
            f"{self._tables}/{segment(self._name)}/realtime",
            body={"enabled": bool(enabled)},
        )

    def changes(self, events: Optional[Iterable[str]] = None) -> Iterator[RowChange]:
        """Yields this table's row changes as they happen, for as long as you
        iterate. With the API key every change arrives; as an end user
        (``client.as_user(token).table(...)``) only rows the table's access
        rules let them read. Realtime must be on (:meth:`set_realtime`).

        .. code-block:: python

            for change in client.table("orders").changes(["insert"]):
                notify_kitchen(change.record)

        It reconnects by itself; changes made while it was disconnected are
        not replayed. Blocks the thread: run it in its own.
        """
        return stream_changes(
            self._transport,
            self._credentials,
            f"{self._tables}/{segment(self._name)}/changes",
            normalize_events(events),
        )

    def _ignoring(self, code: str, path: str, body: Any) -> bool:
        try:
            self._transport.send_as(self._credentials(), "POST", path, body=body)
            return True
        except InterludeError as err:
            if err.code == code:
                return False
            raise

    def list(
        self,
        *,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
        order_by: Optional[str] = None,
        order: Optional[Literal["ASC", "DESC"]] = None,
        filters: Optional[Iterable[FilterLike]] = None,
    ) -> list[Row]:
        """The matching rows. For paging use :meth:`page`, which also says
        whether there are more."""
        return self.page(
            limit=limit, offset=offset, order_by=order_by, order=order, filters=filters
        ).rows

    def page(
        self,
        *,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
        order_by: Optional[str] = None,
        order: Optional[Literal["ASC", "DESC"]] = None,
        filters: Optional[Iterable[FilterLike]] = None,
    ) -> Page:
        """One page of rows, and whether another page follows::

            offset = 0
            while True:
                page = table.page(limit=100, offset=offset)
                handle(page.rows)
                if not page.has_more:
                    break
                offset += 100
        """
        params: list[tuple[str, str]] = []
        if limit is not None:
            params.append(("limit", str(limit)))
        if offset is not None:
            params.append(("offset", str(offset)))
        if order_by:
            params.append(("order_by", order_by))
        if order:
            params.append(("order", order))
        params += _filter_params(filters)
        data, meta = self._send("GET", "", params=params)
        return Page(rows=data or [], has_more=bool(meta.get("has_more")))

    def summarize(
        self,
        *,
        measure: Optional[Measure] = None,
        column: Optional[str] = None,
        group_by: Optional[str] = None,
        filters: Optional[Iterable[FilterLike]] = None,
    ) -> Summary:
        """Count, total, average, lowest or highest of the matching rows.

        ``measure`` defaults to ``"count"``. ``sum`` and ``avg`` need a number
        column; ``min`` and ``max`` a number, text or date column. With
        ``group_by``, one result per value of that column, largest first (at
        most 50).
        """
        params: list[tuple[str, str]] = []
        if measure:
            params.append(("measure", measure))
        if column:
            params.append(("column", column))
        if group_by:
            params.append(("group_by", group_by))
        params += _filter_params(filters)
        data, _ = self._send("GET", "/summary", params=params)
        return Summary(
            groups=[SummaryGroup(key=g.get("key"), value=g.get("value"))
                    for g in data.get("groups") or []],
            truncated=bool(data.get("truncated")),
        )

    def get(self, id: str) -> Row:
        data, _ = self._send("GET", f"/{segment(id)}")
        return data

    def insert(self, row: Row) -> Row:
        data, _ = self._send("POST", "", body=row)
        return data

    def update(self, id: str, row: Row) -> Row:
        data, _ = self._send("PATCH", f"/{segment(id)}", body=row)
        return data

    def delete(self, id: str) -> None:
        self._send("DELETE", f"/{segment(id)}")

    def update_matching(
        self, row: Row, *, filters: Iterable[FilterLike], expected: int
    ) -> int:
        """Sets ``row``'s fields on every matching row. Returns how many rows
        changed.

        ``expected`` is how many rows you expect the filters to match. If they
        match a different number when the request runs, nothing changes and
        :class:`InterludeError` ``row_count_mismatch`` is raised, its
        ``details`` ``{"expected": n, "actual": m}``. At least one filter; at
        most 10,000 rows. Needs the API key or an account; an end user cannot.
        """
        data, _ = self._send(
            "PATCH", "", body=row, params=_matching_params(filters, expected)
        )
        return int(data["affected"])

    def delete_matching(self, *, filters: Iterable[FilterLike], expected: int) -> int:
        """Deletes every matching row. Returns how many were deleted. The
        same ``expected`` rule as :meth:`update_matching`."""
        data, _ = self._send("DELETE", "", params=_matching_params(filters, expected))
        return int(data["affected"])

    def _send(
        self,
        method: str,
        path: str,
        *,
        body: Optional[Any] = None,
        params: Optional[list[tuple[str, str]]] = None,
    ) -> tuple[Any, dict[str, Any]]:
        return self._transport.send_as(
            self._credentials(), method, self._path + path, body=body, params=params
        )


def _filter_params(filters: Optional[Iterable[FilterLike]]) -> list[tuple[str, str]]:
    params = []
    for f in filters or ():
        column, op, value = (f.column, f.op, f.value) if isinstance(f, Filter) else f
        params.append(("filter", f"{column}.{op}.{_format_value(value)}"))
    return params


def _format_value(value: Any) -> str:
    # str(True) is "True"; the API, like every other client, sends "true".
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _matching_params(filters: Iterable[FilterLike], expected: int) -> list[tuple[str, str]]:
    return _filter_params(filters) + [("expected", str(expected))]
