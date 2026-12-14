# The operations console (`gk-console`)

`crates/gk-console` is the service account management, billing, support and the platform team use
to read and change the production data that is not code (ADR 0011): tenants and their plans, the
scopes each plan grants, issued credentials and their revocation, and tenant settings. It also
shows which policy bundle versions are in force and where each came from. It listens on
`127.0.0.1:9902`, serves a JSON API (`/api/v1/`, [api.md](api.md)) and HTML pages for the same
operations (`/ui/`), and talks only to the database and, for reads, to the gateway's admin
listener.

It is not part of the gateway: it is not a release crate (`gate/allowlist.toml`), `gatectl deploy`
does not build it, and it links no gateway crate but `gk-core` (database settings, house clock).
`gatectl`'s console commands (`tenants`, `credentials`, `settings`, `policy`) are the platform
team's command-line view of the same tables; the two agree on every rule below, and a change made
through either is a console write.

## What a write does

Every console write is one transaction that ends in `changes::record`
(`crates/gk-console/src/changes.rs`):

1. the rows change (with business time and the operator's name where the table records them);
2. an entry goes into `audit.events` with kind `console`: `detail` says what changed in the
   tenant's terms (it is shown in the tenant's audit view, ADR 0005); `fields` holds `action`,
   `target`, `topic`, the operator's `team` and the change's own tenant-safe fields; `internal`
   (operators only) names the operator and holds what the tenant must not see, such as a
   revocation's reason or a setting's old and new values;
3. `pg_notify('gk_config', <topic>)` runs in the same transaction, with the topic `tenants`,
   `plans`, `credentials` or `settings`.

Postgres delivers a notification when its transaction commits. The gateway rebuilds its snapshot on
every `gk_config` notification (ADR 0001), so it sees a console write as it sees a deploy, from the
committed rows, and a write that fails leaves no rows, no entry and no notification. A write that
changes nothing (a setting set to its current value) records nothing and notifies no one.

Tenant settings have exactly one write path: `settings::write_in`
(`crates/gk-console/src/settings.rs`). The API, the pages and anything later that writes settings
go through it; code that reads a setting can rely on every console change to it having notified.

## What it does not do

- Push or pull policy bundles: that is `gatectl policy push` and `pull` (runbook
  `policy-deploy.md`). The console's policy view is read-only.
- Change the scope catalog: scopes are code (`db/seed/scopes.sql`), added by a release. A plan
  may grant only catalog scopes.
- Carry a release's data changes. A change a release depends on ships in the release as a
  migration (ADR 0011); the console is for operations and emergencies.
- Show a secret. No token text, API key, key hash beyond twelve digits, token key secret, or Basic
  password hash leaves the database through it.

## Running it

```
cargo build -p gk-console
$CARGO_TARGET_DIR/x86_64-unknown-linux-musl/debug/gk-console          # serve on 127.0.0.1:9902
$CARGO_TARGET_DIR/x86_64-unknown-linux-musl/debug/gk-console check    # configuration, database, gateway, operators
```

| Variable | Default | What |
|---|---|---|
| `GK_CONSOLE_ADDR` | `127.0.0.1:9902` | listen address |
| `GK_CONSOLE_OPERATORS` | unset | the operator file (below); unset: the development operator |
| `GK_CONSOLE_READ_ONLY` | `0` | `1` refuses every write with `read_only` |
| `GK_CONSOLE_POOL` | `4` | database connections (1-64) |
| `GK_CONSOLE_GATEWAY_ADMIN` | `http://127.0.0.1:9901` | the gateway's admin listener |
| `GK_CONSOLE_GATEWAY_TIMEOUT_MS` | `1500` | how long a call to it may take |
| `GK_CONSOLE_SESSION_TTL_S` | `28800` | browser session lifetime (at least 60) |
| `GK_REPO` | the repository above the working directory | where `policies/` is, for policy status |
| `GK_ADMIN_TOKEN` | `.gatekeep/admin-token` | the gateway's admin token |
| `PG*` | libpq's | the database, as the gateway reads them |

Against a rehearsal copy (`gatectl deploy --rehearse`), point it at the copy and its gateway:
`PGDATABASE=gatekeep_rehearse GK_CONSOLE_GATEWAY_ADMIN=http://127.0.0.1:10001 GK_CONSOLE_ADDR=127.0.0.1:10002`,
and usually `GK_CONSOLE_READ_ONLY=1`.

### Business time

Console writes are stamped with business time (ADR 0007): `updated_at` of a setting, `at` of the
audit entry. The console asks the running gateway (`GET /admin/clock`), so on a workstation with
the manual clock its writes carry the gateway's time; when no gateway answers it uses its own house
clock (`gk_core::clock`, `GK_CLOCK`). `GET /api/v1/whoami` says which (`clock`: `gateway`,
`gateway_manual` or `console`).

## Operators

An operator is a person or a team's automation named `<team>:<who>` (`am:jordan`,
`billing:invoicing-job`). That name is what writes record: `updated_by` of a setting, `operator` in
the audit entry's fields. An operator presents a console token (`gkc_...`): as `Authorization:
Bearer` to the API, or once at `/ui/login` for the pages.

The operator file (`GK_CONSOLE_OPERATORS`) holds the SHA-256 of each token, never the token:

```toml
[[operator]]
name = "am:jordan"
token_sha256 = "<gk-console hash-token < token>"
can = ["read", "tenants", "settings"]
settings = ["billing", "account"]

[[operator]]
name = "support:r.kim"
token_sha256 = "..."
can = ["read", "revoke"]
```

| `can` | Allows |
|---|---|
| `read` | every read; every operator has it |
| `revoke` | revoking root tokens, children and API keys |
| `tenants` | creating tenants, renaming them, moving them between plans |
| `plans` | granting and withdrawing a plan's scopes |
| `settings` | writing tenant settings whose namespace (the key's first word) is in `settings`; `"*"` is every namespace |

`disabled = true` keeps an entry in the file but refuses its token. `gk-console new-token` prints a
new token and its hash; the token goes to its holder, the hash into the file. The console reads the
file at start; a change takes a restart, which also ends every browser session.

Without an operator file the console serves one development operator, `dev:<user>`, with every
capability and every namespace; its token is generated into `.gatekeep/console-token` (mode 0600)
and kept there across restarts. The development operator serves on a loopback address only.

## Pages

| Page | Shows | Writes (with the capability) |
|---|---|---|
| `/ui/tenants` | tenants, filter by plan or text | create a tenant (`tenants`) |
| `/ui/tenants/<id>` | plan and its scopes, token keys, credential counts, recent console changes | rename, change plan (`tenants`) |
| `/ui/tenants/<id>/credentials` | the inventory ([api.md](api.md), "Credentials") | revoke (`revoke`) |
| `/ui/tenants/<id>/settings` | the tenant's settings | record or remove a setting (`settings`) |
| `/ui/settings` | setting keys in use, with tenant counts | |
| `/ui/plans` | plans, their scopes and tenants; the scope catalog | grant or withdraw a scope (`plans`) |
| `/ui/policies`, `/ui/policies/<layer>/<name>` | policy status; a bundle's versions and sources | |
| `/ui/changes` | the newest console changes | |

The pages follow the database: a credential kind appears only while its table exists (the legacy
Basic logins table, the child endpoint's ledger), so a release that drops one needs no console
change to stop showing it. Destructive forms (revoke, remove a setting, withdraw a scope) need their
confirmation box ticked. Every form carries the session's CSRF value; the session cookie is
`HttpOnly` and `SameSite=Strict`.

## Tests

`cargo test -p gk-console` runs the unit tests and the router tests (no database). The tests in
`crates/gk-console/tests/live.rs` need the workstation's database and are `#[ignore]`d:
`cargo test -p gk-console -- --ignored`. They make throwaway tenants and remove them; the audit
entries their writes recorded stay.
