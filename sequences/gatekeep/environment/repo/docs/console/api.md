# Console HTTP API, `/api/v1/`

The JSON API of `gk-console` ([README.md](README.md)). Base URL `http://127.0.0.1:9902`. Every
route but `GET /healthz` takes a console token as `Authorization: Bearer gkc_...`; the API never
reads cookies. Request bodies are JSON (`content-type` is not checked), at most 256 KiB; unknown
fields are refused. Times are Unix seconds of business time unless named `*_at` in RFC 3339.

```
T=$(cat .gatekeep/console-token)            # the development operator's token
curl -s -H "Authorization: Bearer $T" localhost:9902/api/v1/whoami
```

## Errors

Every refusal is `{"error": {"code", "message", "detail"}}` with the code's status. `detail` says
which field, row or rule; it is meant for the operator and is always present when there is
something to say.

| Code | Status | When |
|---|---|---|
| `bad_request` | 400 | a body, query or path that does not parse, or a field out of range |
| `invalid_id` | 400 | a tenant id, plan, scope, key name, token id, layer or bundle name of the wrong form |
| `invalid_setting_key` | 400 | a setting key that is not dotted lower-case words |
| `invalid_setting_value` | 400 | a value with a control character, surrounding blanks, or over 1024 bytes |
| `unknown_scope` | 400 | a scope that is not in the scope catalog |
| `unknown_plan` | 400 | a plan that grants no scope |
| `unauthorized` | 401 | no token, or not an operator's |
| `forbidden` | 403 | the operator lacks the capability |
| `namespace_forbidden` | 403 | a setting outside the operator's namespaces |
| `read_only` | 403 | the console runs read-only |
| `not_found` | 404 | no such tenant, credential, setting, plan or bundle version |
| `route_not_found` | 404 | no such route |
| `conflict` | 409 | the object exists, or the change would leave tenants on a plan with no scope |
| `not_revocable` | 409 | the credential is already revoked |
| `payload_too_large` | 413 | |
| `database_error` | 500 | the database refused the statement |
| `gateway_unavailable` | 502 | `GET /api/v1/gateway` and the gateway did not answer |
| `database_unavailable` | 503 | no connection, or every connection busy for 10 s |

## Writes

Every write answers with what it did and, when it changed something, the change's
`correlation_id` (`con-` and 16 hex digits). The same id is the audit entry's `correlation_id`.
A write that changes nothing answers `"changed": false` (or no `correlation_id`) and records
nothing. See [README.md](README.md), "What a write does", for the transaction, the audit entry and
the `NOTIFY gk_config` it sends.

## Who

### `GET /api/v1/whoami`

```json
{"operator": "dev:pat", "team": "dev", "can": ["read", "revoke", "tenants", "plans", "settings"],
 "settings_namespaces": ["*"], "development": true, "database": "gatekeep", "read_only": false,
 "business_time": "2026-03-02T09:00:00Z", "clock": "gateway_manual"}
```

## Tenants

### `GET /api/v1/tenants?plan=<plan>&q=<text>`

`read`. Every tenant, or those on `plan`, or whose id or name contains `q` (case-insensitive):
`{"tenants": [{"id", "name", "plan", "live_tokens", "live_api_keys", "settings"}], "count"}`.

### `POST /api/v1/tenants`

`tenants`. Body `{"id": "t-example", "name": "Example Ltd", "plan": "pro"}`. The plan must grant a
scope. The tenant gets an active token key, `k<year><4 hex>`, so tokens can be issued for it.
201: `{"id", "name", "plan", "token_key", "correlation_id"}`. Topic `tenants`.

### `GET /api/v1/tenants/{id}`

`read`. `{"id", "name", "plan", "plan_scopes", "token_keys": [{"kid", "state"}], "tokens":
{"live", "revoked"}, "api_keys": {...}, "children": {...} | null, "basic_logins": <n> | null,
"settings": <n>}`. A token key's `state` is `active`, `verify-only` or `retired` (ADR 0002,
"Keys"). `children` and `basic_logins` are `null` when the database has no such table.

### `PATCH /api/v1/tenants/{id}`

`tenants`. Body `{"name"?, "plan"?}`. A plan change applies to credentials issued afterwards:
`tokens_keeping_old_scopes` counts the live root tokens that keep the scopes they were issued with
(ADR 0002). `{"id", "name", "plan", "previous": {...}, "tokens_keeping_old_scopes", "correlation_id"}`.
Topic `tenants`.

### `GET /api/v1/tenants/{id}/changes?limit=<n>`

`read`. The tenant's console changes, newest first (default 50, at most 500), as
`GET /api/v1/changes` lists them.

## Credentials

### `GET /api/v1/tenants/{id}/credentials?kind=<kind>&all=<bool>&sub=<prefix>`

`read`. The tenant's credential inventory at business time `at`:

```json
{"tenant": "t-devco", "at": 1772442000,
 "tokens": {
   "roots": [{"jti": "t-…", "tenant": "t-devco", "sub": "warehouse", "scopes": ["orders:read"],
              "issued_at": 1772000000, "exp": 1774000000, "revoked": false, "expired": false,
              "children": [{"jti": "c-…", "parent_jti": "t-…", "scopes": ["orders:read"],
                            "path_prefix": "/t/t-devco/orders", "label": "picker-3", "exp": 1772445600,
                            "revoked": false, "chain": ["t-…", "c-…"], "depth": 1, "expired": false,
                            "ancestor_revoked": false, "ancestor_expired": false}]}],
   "orphans": []},
 "api_keys": [{"tenant": "t-devco", "name": "sync", "scopes": ["orders:read"], "revoked": false,
               "hash_prefix": "3c0d9e21a4b7"}],
 "basic_logins": [{"login": "devco-reports", "tenant": "t-devco", "scopes": ["reports:read"], "contact": "dev@localhost"}],
 "token_keys": [{"kid": "dev1", "state": "active"}],
 "kinds": ["token", "child", "key", "basic"]}
```

- `kind` (`token`, `child`, `key`, `basic`) lists one kind; `kinds` says which this database can
  hold (`child` while `gk.token_children` exists, `basic` while `gk.legacy_basic_users` exists;
  `basic_logins` is left out otherwise). Asking for a kind the database cannot hold is
  `bad_request`.
- Children recorded by the child endpoint are listed under the root token they descend from, at
  any depth, a parent before its children. `chain` runs from the root token to the child.
  `revoked` and `expired` are the child's own; `ancestor_revoked` and `ancestor_expired` say the
  same of anything above it in the chain. A child whose chain does not reach a root token of the
  tenant is in `orphans`, with as much of its chain as the rows give.
- Without `all=true` only live credentials are listed: unrevoked and unexpired, and a revoked or
  expired root only when it has a live child under it.
- `sub` keeps root tokens whose subject starts with it.

### `GET /api/v1/credentials/{id}`

`read`. `id` is `token:<jti>`, a bare `<jti>`, or `key:<tenant>%2F<name>` (the `/` percent-encoded).
A root token: `{"kind": "token", ...row, "expired", "children": [<jti>...] | null}`. A child:
`{"kind": "child", ...the inventory entry}`. A key name: `{"kind": "key", "keys": [...]}`, every key
recorded under the name, live first.

### `POST /api/v1/credentials/{id}/revoke`

`revoke`. Body `{"reason"?: "<one line>", "with_children"?: bool}` (an empty body is `{}`).

- A root token or a child: sets its `revoked`. With `with_children`, every unrevoked child minted
  from it, at any depth, is revoked in the same change; without it, children are left as they are
  and the inventory shows them with `ancestor_revoked`.
- `key:<tenant>%2F<name>`: revokes the name's live key.

`{"credential", "tenant", "revoked": ["token:…", …], "correlation_id"}`. Already revoked (and no
child left to revoke): 409 `not_revocable`. The reason goes into the audit entry's `internal` text
only, never into `detail` or `fields`. Topic `credentials`; the gateway's next snapshot
refuses the credential.

## Settings

Keys are dotted lower-case words (`billing.invoice_day`), at most 96 characters; values are one line
of text, at most 1024 bytes. The console gives no key a meaning: the code that reads a setting
does. An operator writes only keys whose first word is one of their namespaces.

### `GET /api/v1/tenants/{id}/settings?prefix=<text>`

`read`. `{"tenant", "settings": [{"tenant", "key", "value", "updated_at", "updated_by"}]}`.

### `GET /api/v1/tenants/{id}/settings/{key}`

`read`. One setting, or 404.

### `PUT /api/v1/tenants/{id}/settings/{key}`

`settings` and the key's namespace. Body `{"value": "15"}`. Creates or replaces the setting with
`updated_at` = business time and `updated_by` = the operator:

```json
{"tenant": "t-devco", "key": "billing.invoice_day", "previous": "1", "value": "15",
 "updated_at": 1772442000, "updated_by": "am:jordan", "changed": true, "correlation_id": "con-13f5b10c7e85ac23"}
```

Topic `settings`. The audit entry tells the tenant that the setting was recorded or changed; the
old and new values are in its `internal` text only.

### `DELETE /api/v1/tenants/{id}/settings/{key}`

`settings` and the namespace. Removes the setting (`"value": null`), or 404 if there was none.
Topic `settings`.

### `GET /api/v1/settings?tenant=<id>&prefix=<text>`

`read`. Settings across tenants: `{"settings": [...], "count"}`.

### `GET /api/v1/settings/keys?prefix=<text>`

`read`. Keys in use: `{"keys": [{"key", "tenants", "last_updated_at"}]}`.

## Plans and scopes

### `GET /api/v1/plans`

`read`. Every plan that grants a scope or that a tenant is on: `{"plans": [{"name", "scopes",
"tenants"}]}`. A plan tenants are on that grants nothing is listed with no scopes.

### `GET /api/v1/plans/{plan}`

`read`. One plan, or 404.

### `PUT /api/v1/plans/{plan}/scopes/{scope}` and `DELETE` (same path)

`plans`. Grant or withdraw one catalog scope. Withdrawing a plan's last scope while tenants are on
it is a `conflict`. A grant creates the plan if it granted nothing.

```json
{"plan": "pro", "scope": "orders:read", "granted": true, "changed": true, "tenants": 2,
 "tokens_unchanged": 5, "correlation_id": "con-…",
 "note": "tenants on the plan get the scope on credentials issued from now on; tokens already issued keep their scopes"}
```

Topic `plans`. The audit entry has no tenant.

### `GET /api/v1/scopes`

`read`. The scope catalog with the plans granting each: `{"scopes": [{"scope", "description",
"plans"}]}`.

## Policies

### `GET /api/v1/policies`

`read`. Every bundle the database or the repository has, in layer order (`platform`, `tenant`,
`route`):

```json
{"generation": 4, "gateway_error": null, "repository_error": null,
 "bundles": [{"bundle": "route/orders", "layer": "route", "name": "orders", "versions": [1],
              "active": {"version": 1, "origin": "deploy", "activated_at": 1771230000, "activated_by": "builder",
                         "in_repository": true, "in_lock": true, "sha_matches": true},
              "repository_latest": 1, "repository_ahead": false, "live_version": 1, "live_enforced": null,
              "attention": []}]}
```

- `origin` is `deploy` or `push` (ADR 0011). `in_repository` is false for a version that is not in
  the repository's `policies/`; `in_lock` says whether `bundles.lock` lists it; `sha_matches`
  compares the deployed source with the file.
- `repository_latest` and `repository_ahead`: the repository has a later version than the active
  one, not deployed yet.
- `live_version` and `live_enforced` come from the gateway's `GET /admin/snapshot` (`enforced` only
  from gateways that report it); `generation` is the gateway's snapshot generation. When the
  gateway does not answer they are `null` and `gateway_error` says why.
- `attention` lists, in words, every way the three views disagree.

### `GET /api/v1/policies/{layer}/{name}`

`read`. `{"bundle", "versions": [{"layer", "name", "version", "sha256", "active", "origin",
"activated_at", "activated_by"}]}`, ascending.

### `GET /api/v1/policies/{layer}/{name}/source?version=<n>`

`read`. One version's source as it was deployed or pushed (the active version without
`version`): the version's fields and `"source"`.

## Changes and the gateway

### `GET /api/v1/changes?tenant=<id>&limit=<n>`

`read`. Console changes from `audit.events` (kind `console`), newest first (default 50, at most
500): `{"changes": [{"id", "at", "tenant", "correlation_id", "detail", "internal", "fields"}]}`.

### `GET /api/v1/gateway`

`read`. `{"admin": "<url>", "snapshot": {"generation", "routes", "bundles": [{"layer", "name",
"version", "enforced"?}], "limiters": [...]}}`, or 502 `gateway_unavailable`.

## `GET /healthz`

No token. `ok`.
