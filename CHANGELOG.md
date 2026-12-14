# Changelog

## 0.12.0

### Removed

- 0.11.0's preview APIs, published before they were ready. Upgrade from
  0.11.0; nothing else changed.

## 0.10.0

### Added

- **Scheduled jobs**, `client.schedules`: `create`, `list`, `get`, `update`,
  `rotate_secret`, `delete`, `run_now`, `runs`. Runs are signed like
  webhooks: check them with `verify_webhook`.

## 0.9.0

### Added

- **`client.list_tables()`** and **`table(name).columns()`**: the project's
  tables and a table's columns.
- **`client.emails.send(...)`**: email your project's verified users, within
  the plan's monthly allowance.

## 0.8.0

### Added

- **Organizations.** `client.orgs` (as the project) and
  `client.as_user(token).orgs` (as a user): `create`, `list`, `get`,
  `rename`, `delete`, `members`, `set_role`, `remove_member`, `invite`,
  `invites`, `revoke_invite`, `my_invites`, `accept_invite`,
  `decline_invite`.
- **`set_access(org_column=..., select="org", ...)`** with the modes `org`
  and `org_admin`.

## 0.7.0

### Added

- **Realtime.** `table(name).changes(events=None)` yields a table's row
  changes (`RowChange`) as they happen, reconnecting by itself. As an end
  user (`as_user(token).table(...)`) only rows their access rules let them
  read arrive. `table(name).set_realtime(True)`, as the project owner, turns
  it on.
- **Webhooks.** `client.webhooks.create / list / get / update / rotate_secret
  / delete / deliveries`, with the project owner's account session.
- **`verify_webhook(body, signature, secret)`** checks a webhook request and
  returns its payload.

## 0.6.0

### Added

- **Public files.** `storage.upload(..., public=True)` gives the file a
  permanent link, `obj.url`, that anyone can open with no key or session.
  `storage.public_url(id)` builds it from a stored ID. Private is the default,
  and it is fixed at upload.
- **`storage.set_access(end_user_uploads=..., max_file_bytes=...,
  max_user_bytes=..., content_types=...)`** and `storage.get_access()`: let a
  browser app's signed-in users upload their own files, within limits. Needs
  the owner's account session.
- `StorageObject` has `public`, `end_user_id` and `url`; new `StorageAccess`.

## 0.5.0

### Added

- **A manager column in access rules.** ``manager_column`` names a second `uuid`
  column, and the new `"owner_or_manager"` rule lets a row through for the
  user in either column. It is for `select` and `delete` only, so a manager
  can see and remove a row but never write one in someone else's name. Use it
  when a row belongs to one user and concerns another: a claim on a wishlist,
  which the list's owner may clear.

### Changed

- `create` works with the project owner's account session as well as the API
  key, so a setup script can do everything with one sign-in.

## 0.4.0

### Added

- **`client.table(name).create(columns)`** creates a table and any columns it
  lacks, and leaves what exists alone, so a setup script can run again. A
  column is its type (`"text"`) or a dict with `type` and any of `nullable`,
  `unique` and `default`. Needs the API key.
- **`interlude.DEFAULT_BASE_URL`**, Interlude's API address, for what must
  name it outside the SDK.
- **`client.table(name).set_access(select=..., insert=..., update=...,
  delete=..., owner_column=...)`** sets a table's access rules for your app's
  users. Needs the project owner's account session.

## 0.3.0

### Changed

- **`auth.get_user()` and `as_user()` take the `Authorization` header as it
  arrives.** `Bearer ` is stripped, so a server can pass
  `request.headers.get("authorization")` straight through. A bare token works
  as before.

## 0.2.0

The SDK now covers what a server needs, not just projects and API keys.

### Added

- **Tables.** `client.table(name)` with `list`, `page` (rows plus `has_more`),
  `get`, `insert`, `update`, `delete`, `summarize`, `update_matching` and
  `delete_matching`. Filters as `(column, op, value)` tuples or `Filter`.
- **Storage.** `client.storage.upload()` takes bytes, a path or a binary file
  object and runs the presign, PUT and confirm steps in one call. Also `list`,
  `get` (with a presigned `download_url`) and `delete`.
- **Your app's users.** `client.auth.get_user(token)` says who an end user's
  access token belongs to. `client.as_user(token).table(name)` reads and
  writes rows as that user, within the table's access rules.
- **Account sign-in.** `client.account.sign_in()`, `sign_up()`, `sign_out()`
  and `me()`. After signing in, the access token is renewed before it expires
  and once more if the API refuses it. Safe across threads: concurrent
  callers share one refresh.
- **`InterludeError.details`**, for example `{"expected", "actual"}` on
  `row_count_mismatch`.
- `Client` is a context manager, and has `close()`.

### Changed

- **`Client()` takes keyword credentials.** `api_key`, `publishable_key` and
  `project_id` join `access_token`, which is still the first positional
  argument, so `Client(token)` keeps working. A client without an account
  credential is now valid; `client.projects` and `client.api_keys` raise
  `access_token_required` when used without one, instead of `Client("")`
  raising `ValueError`.
- **The exception is `InterludeError`.** `ClientError` is still exported as
  the same class, so existing `except ClientError` code keeps working.
- **The fallback error code is `unknown_error`** (was `unknown`), for a
  response with no Interlude error body, matching the other SDKs.
- **IDs are encoded into the URL.** A project or key ID containing `/`, `?`
  or `../` used to be pasted into the path as is, which could send the
  request, credentials included, to a different endpoint.

### Fixed

- **Timestamps parse on Python 3.10.** The API writes nine fractional digits,
  which `datetime.fromisoformat` rejects before Python 3.11.
- **A network failure raises `InterludeError`** (`network_error`), not a raw
  `httpx` exception.

## 0.1.0

Projects and API keys, with an account access token.
