# interlude-sdk

The Python client for [Interlude](https://useinterlude.com), for servers, scripts and CLIs: table rows, file storage, your app's users, and managing projects and API keys.

```bash
pip install interlude-sdk
```

Package name `interlude-sdk`; import name `interlude`. Python 3.10+.

## Tables

Once, from a setup script. Safe to run again: it adds what is missing and
leaves the rest alone.

```python
client.table("todos").create({
    "owner_id": {"type": "uuid", "nullable": False},
    "title": {"type": "text", "nullable": False},
    "done": {"type": "boolean", "nullable": False, "default": False},
    "note": "text",
})

# Which rows your app's users may touch. Needs the owner's account session.
owner = Client(project_id="proj_123")
owner.account.sign_in(email, password)
owner.table("todos").set_access(
    owner_column="owner_id", select="owner", insert="owner", update="owner", delete="owner"
)

# A claim belongs to whoever made it; the list's owner may also see and clear
# it. "owner_or_manager" is for select and delete only.
owner.table("claims").set_access(
    owner_column="claimer_id", manager_column="list_owner",
    select="owner_or_manager", insert="owner", update="none", delete="owner_or_manager",
)
```

## Rows, as your server

```python
import os
from interlude import Client

client = Client(project_id="proj_123", api_key=os.environ["INTERLUDE_API_KEY"])
todos = client.table("todos")

todo = todos.insert({"title": "Ship it", "done": False})
todos.update(todo["id"], {"done": True})
open_todos = todos.list(filters=[("done", "eq", False)], order_by="created_at", order="DESC")

# Paging: no total count, just whether there is more.
offset = 0
while True:
    page = todos.page(limit=100, offset=offset)
    ...
    if not page.has_more:
        break
    offset += 100

# Count, sum, avg, min, max; optionally grouped.
summary = todos.summarize(measure="count", group_by="list")

# Change or delete many rows, only if the filters match as many as you expect.
todos.update_matching({"done": True}, filters=[("list", "eq", "inbox")], expected=12)
```

Filters are `(column, op, value)` tuples or `Filter(column, op, value)`. Ops: `eq`, `neq`, `gt`, `gte`, `lt`, `lte`, `contains` (text, case-insensitive), `is` (`"null"` or `"not_null"`). Every filter must hold.

## Files

```python
obj = client.storage.upload("report.pdf")                         # a path
obj = client.storage.upload(b"...", file_name="notes.txt")        # bytes
with open("photo.jpg", "rb") as f:
    obj = client.storage.upload(f)                                # a file object

link = client.storage.get(obj.id).download_url                    # presigned, expires
client.storage.delete(obj.id)

obj = client.storage.upload("logo.png", public=True)              # anyone can open obj.url
client.storage.public_url(obj.id)                                 # the same permanent link, from an ID
```

A public file is readable by anyone with its link, with no key or session; private is the default, and it is fixed at upload.

To let a browser app's signed-in users upload their own files (off by default), set the project's rules once with the owner's account session:

```python
client.account.sign_in(email=email, password=password)
client.storage.set_access(
    end_user_uploads=True,
    max_file_bytes=5 * 1024 * 1024,     # per file; the default
    max_user_bytes=50 * 1024 * 1024,    # per user, all files; the default
    content_types=["image/jpeg", "image/png"],  # empty accepts any
)
client.storage.get_access()
```

## Your app's users

Your app signs its users in with the JavaScript SDK and sends their access token to your server. Pass the project's publishable key to work with it:

```python
client = Client(
    project_id="proj_123",
    api_key=os.environ["INTERLUDE_API_KEY"],
    publishable_key="il_pk_v1_...",
)

user = client.auth.get_user(request.headers.get("authorization"))  # who sent this request? 401 if the token is bad

# Read and write rows *as that user*: the table's access rules apply, and the
# API key is not sent.
mine = client.as_user(token).table("todos").list()
```

Prefer `as_user()` over the API key whenever you act on a user's behalf. The API key bypasses the access rules that keep one user out of another's rows.

## Projects and API keys

These act for an Interlude account, so they take an account credential rather than a project key:

```python
from interlude.models import CreateProjectRequest, CreateAPIKeyRequest

client = Client()
client.account.sign_in(email="you@example.com", password="...")   # renews its token itself
# or: Client(os.environ["INTERLUDE_ACCESS_TOKEN"])                 # used as is

project = client.projects.create(CreateProjectRequest(name="My App", slug="my-app"))
key = client.api_keys.create(project.id, CreateAPIKeyRequest(name="server", role="DEVELOPER"))
print(key.key)  # shown once; store it as a secret
```

## Realtime and webhooks

```python
owner.table("orders").set_realtime(True)  # once, as the project owner

for change in client.table("orders").changes(["insert"]):  # blocks; run in its own thread
    notify_kitchen(change.record)

hook = owner.webhooks.create(table="orders", events=["insert"], url="https://example.com/hooks/interlude")
# hook.secret is shown only now. On the receiver:
event = verify_webhook(request.body, request.headers.get("Interlude-Signature"), secret)
```

## Scheduled jobs

```python
job = owner.schedules.create(
    name="nightly cleanup", cron="0 2 * * *", timezone="Africa/Lagos",
    url="https://example.com/jobs/cleanup",
)
# job.secret is shown only now. Runs are signed like webhooks:
run = verify_webhook(request.body, request.headers.get("Interlude-Signature"), secret)
owner.schedules.run_now(job.id)  # test your endpoint without waiting
```

## Errors

Everything raises `interlude.InterludeError` with `code`, `message`, `status_code` and `details`. `status_code` is `0` when the SDK refused to send a request (`project_id_required`, `publishable_key_required`, `file_name_required`, ...) or could not reach the API (`network_error`). The codes are the API's own, shared with the JavaScript and Go SDKs.

```python
from interlude import InterludeError

try:
    todos.delete_matching(filters=[("done", "eq", True)], expected=10)
except InterludeError as err:
    if err.code == "row_count_mismatch":
        print(err.details)  # {"expected": 10, "actual": 14}
```

A key passed in the wrong place (a secret key as `publishable_key`, say) raises `ValueError` from `Client()` immediately.

`Client` is safe to share between threads. Use it as a context manager, or call `close()`, to release its connections.

See [CHANGELOG.md](CHANGELOG.md) for what changed between releases.
