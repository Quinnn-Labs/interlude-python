"""The data plane: rows, as the server and as an end user."""

import json

import pytest
from conftest import Recorder, build_client, fail, ok

from interlude import Filter, InterludeError

API_KEY = "il_sk_v1_secret"
PUBLISHABLE_KEY = "il_pk_v1_public"
ROWS = "/projects/proj_1/tables/todos/rows"


def server(recorder, **extra):
    return build_client(recorder, project_id="proj_1", api_key=API_KEY, **extra)


def test_insert_sends_the_api_key_and_the_row():
    rec = Recorder(ok({"id": "r1", "title": "Ship"}, status=201))

    row = server(rec).table("todos").insert({"title": "Ship"})

    assert row == {"id": "r1", "title": "Ship"}
    assert rec.last.method == "POST"
    assert rec.last.url.path == ROWS
    assert rec.last.headers["X-API-Key"] == API_KEY
    assert "Authorization" not in rec.last.headers
    assert json.loads(rec.last.content) == {"title": "Ship"}


def test_the_api_key_is_never_sent_with_the_publishable_key():
    """The API reads a publishable key without a user token as anonymous, so
    sending both would quietly drop the server to anonymous."""
    rec = Recorder(ok([]))

    server(rec, publishable_key=PUBLISHABLE_KEY).table("todos").list()

    assert rec.last.headers["X-API-Key"] == API_KEY
    assert "X-Publishable-Key" not in rec.last.headers


def test_page_sends_paging_ordering_and_filters_and_reads_has_more():
    rec = Recorder(ok([{"id": "r1"}], meta={"has_more": True}))

    page = server(rec).table("todos").page(
        limit=10,
        offset=20,
        order_by="created_at",
        order="DESC",
        filters=[Filter("done", "eq", False), ("title", "contains", "ship")],
    )

    assert page.rows == [{"id": "r1"}]
    assert page.has_more is True
    params = rec.last.url.params
    assert params["limit"] == "10"
    assert params["offset"] == "20"
    assert params["order_by"] == "created_at"
    assert params["order"] == "DESC"
    # Booleans go out the way every other client sends them, not "False".
    assert params.get_list("filter") == ["done.eq.false", "title.contains.ship"]


def test_list_returns_rows_and_a_missing_meta_means_no_more():
    rec = Recorder(ok([{"id": "r1"}]))

    t = server(rec).table("todos")

    assert t.list() == [{"id": "r1"}]
    assert t.page().has_more is False


def test_ids_and_table_names_stay_inside_their_path_segment():
    rec = Recorder(ok({"id": "x"}))

    server(rec).table("a/b").get("../../api-keys")

    assert rec.last.url.raw_path.decode() == (
        "/projects/proj_1/tables/a%2Fb/rows/..%2F..%2Fapi-keys"
    )


def test_update_and_delete():
    rec = Recorder(ok({"id": "r1", "done": True}), httpx_no_content())

    t = server(rec).table("todos")
    assert t.update("r1", {"done": True}) == {"id": "r1", "done": True}
    assert rec.last.method == "PATCH"
    assert rec.last.url.path == f"{ROWS}/r1"

    assert t.delete("r1") is None
    assert rec.last.method == "DELETE"


def test_summarize():
    rec = Recorder(ok({"groups": [{"key": "eu", "value": 3}], "truncated": False}))

    summary = server(rec).table("todos").summarize(
        measure="sum", column="points", group_by="region", filters=[("done", "eq", True)]
    )

    assert rec.last.url.path == f"{ROWS}/summary"
    assert dict(rec.last.url.params) == {
        "measure": "sum", "column": "points", "group_by": "region", "filter": "done.eq.true",
    }
    assert summary.groups[0].key == "eu"
    assert summary.groups[0].value == 3
    assert summary.truncated is False


def test_update_matching_sends_filters_and_expected_and_returns_affected():
    rec = Recorder(ok({"affected": 2}))

    affected = server(rec).table("todos").update_matching(
        {"done": True}, filters=[("list", "eq", "inbox")], expected=2
    )

    assert affected == 2
    assert rec.last.method == "PATCH"
    assert rec.last.url.path == ROWS
    assert rec.last.url.params.get_list("filter") == ["list.eq.inbox"]
    assert rec.last.url.params["expected"] == "2"
    assert json.loads(rec.last.content) == {"done": True}


def test_row_count_mismatch_keeps_the_details():
    rec = Recorder(fail(409, "row_count_mismatch", details={"expected": 2, "actual": 5}))

    with pytest.raises(InterludeError) as excinfo:
        server(rec).table("todos").delete_matching(filters=[("done", "eq", True)], expected=2)

    assert rec.last.method == "DELETE"
    assert excinfo.value.code == "row_count_mismatch"
    assert excinfo.value.details == {"expected": 2, "actual": 5}


def test_table_without_project_id_is_refused():
    with pytest.raises(InterludeError) as excinfo:
        build_client(Recorder(ok(None)), api_key=API_KEY).table("todos")
    assert excinfo.value.code == "project_id_required"


def test_without_api_key_an_account_token_is_used():
    rec = Recorder(ok([]))

    build_client(rec, access_token="header.payload.sig", project_id="proj_1").table("todos").list()

    assert rec.last.headers["Authorization"] == "Bearer header.payload.sig"
    assert "X-API-Key" not in rec.last.headers


def test_with_only_a_publishable_key_the_request_is_anonymous():
    rec = Recorder(ok([]))

    build_client(rec, project_id="proj_1", publishable_key=PUBLISHABLE_KEY).table("todos").list()

    assert rec.last.headers["X-Publishable-Key"] == PUBLISHABLE_KEY
    assert "Authorization" not in rec.last.headers


def test_as_user_sends_the_users_token_and_publishable_key_never_the_api_key():
    rec = Recorder(ok([]))
    client = server(rec, publishable_key=PUBLISHABLE_KEY)

    client.as_user("user.jwt.token").table("todos").list()

    assert rec.last.headers["Authorization"] == "Bearer user.jwt.token"
    assert rec.last.headers["X-Publishable-Key"] == PUBLISHABLE_KEY
    assert "X-API-Key" not in rec.last.headers


def test_as_user_needs_the_publishable_key():
    with pytest.raises(InterludeError) as excinfo:
        server(Recorder(ok([]))).as_user("user.jwt.token").table("todos")
    assert excinfo.value.code == "publishable_key_required"


def test_network_failure_is_an_interlude_error():
    import httpx

    def handler(request):
        raise httpx.ConnectError("refused")

    with pytest.raises(InterludeError) as excinfo:
        build_client(handler, project_id="proj_1", api_key=API_KEY).table("todos").list()
    assert excinfo.value.code == "network_error"
    assert excinfo.value.status_code == 0


def httpx_no_content():
    import httpx

    return httpx.Response(204)


TABLES = "/projects/proj_1/tables"
COLUMNS = "/projects/proj_1/tables/events/columns"


def test_create_makes_the_table_then_each_column():
    rec = Recorder(ok({}, status=201))

    added = server(rec).table("events").create({
        "title": {"type": "text", "nullable": False},
        "capacity": {"type": "integer", "default": 0},
        "open": {"type": "boolean", "default": True},
        "venue": "text",
    })

    assert added == ["title", "capacity", "open", "venue"]
    assert [r.url.path for r in rec.requests] == [TABLES] + [COLUMNS] * 4
    assert all(r.headers["X-API-Key"] == API_KEY for r in rec.requests)
    bodies = [json.loads(r.content) for r in rec.requests]
    assert bodies[0] == {"name": "events"}
    assert bodies[1] == {"name": "title", "type": "text", "nullable": False}
    assert bodies[2] == {"name": "capacity", "type": "integer", "default": "0"}
    assert bodies[3] == {"name": "open", "type": "boolean", "default": "true"}
    assert bodies[4] == {"name": "venue", "type": "text"}


def test_create_leaves_what_exists_alone():
    rec = Recorder(
        fail(409, "table_already_exists"),
        fail(409, "column_already_exists"),
        ok({}, status=201),
    )

    assert server(rec).table("events").create({"title": "text", "venue": "text"}) == ["venue"]


def test_create_surfaces_any_other_failure():
    rec = Recorder(ok({}, status=201), fail(400, "column_type_unsupported"))

    with pytest.raises(InterludeError) as err:
        server(rec).table("events").create({"bad": "nope"})

    assert err.value.code == "column_type_unsupported"


def test_set_access_puts_all_four_rules():
    rec = Recorder(ok({}))

    server(rec).table("todos").set_access(
        owner_column="owner_id", select="owner", insert="owner", update="owner", delete="none"
    )

    assert rec.last.method == "PUT"
    assert rec.last.url.path == "/projects/proj_1/tables/todos/access"
    assert json.loads(rec.last.content) == {
        "owner_column": "owner_id", "manager_column": "", "org_column": "",
        "select": "owner", "insert": "owner", "update": "owner", "delete": "none",
    }


def test_set_access_sends_the_manager_column():
    rec = Recorder(ok({}))

    server(rec).table("claims").set_access(
        owner_column="claimer_id", manager_column="list_owner",
        select="owner_or_manager", insert="owner", update="none", delete="owner_or_manager",
    )

    assert json.loads(rec.last.content) == {
        "owner_column": "claimer_id", "manager_column": "list_owner", "org_column": "",
        "select": "owner_or_manager", "insert": "owner", "update": "none", "delete": "owner_or_manager",
    }


def test_list_tables_and_columns_describe_the_schema():
    rec = Recorder(
        ok([{"name": "orders", "schema": "project_x", "row_estimate": 3}]),
        ok([{"name": "id", "type": "uuid", "nullable": False, "default": None, "unique": True, "primary_key": True}]),
    )
    client = server(rec)
    assert client.list_tables() == [{"name": "orders", "row_estimate": 3}]
    assert rec.last.url.path == "/projects/proj_1/tables"
    cols = client.table("orders").columns()
    assert cols[0]["primary_key"] is True
    assert rec.last.url.path == "/projects/proj_1/tables/orders/columns"


def test_emails_send_with_the_api_key():
    rec = Recorder(ok({"to_user_id": "u1", "to": "a@x.test", "sent_at": "t"}, status=202))
    sent = server(rec).emails.send(to_user_id="u1", subject="Hi", text="Hello")
    assert sent["to"] == "a@x.test"
    assert rec.last.url.path == "/projects/proj_1/emails"
    assert rec.last.headers["X-API-Key"] == API_KEY
    assert json.loads(rec.last.content) == {"to_user_id": "u1", "subject": "Hi", "text": "Hello"}
