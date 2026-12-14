# The operations console

The console (`gk-console`, [docs/console/](../console/README.md)) changes production data that is
not code; ADR 0011 says what that data is and how it relates to releases. These are the rules for
using and running it.

## Using it

- A console write is in production only. A change a release depends on (credentials the new rules
  no longer allow, settings the new code reads in a new form) ships in the release as a migration;
  never ask an operator to make it by hand before or after a deploy.
- Every write is recorded in the audit trail under your operator name and shown to the tenant in
  their audit view, without your name and without setting values. Write a `reason` on every
  revocation that someone else may have to explain later (a ticket, a request id).
- Revoking a root token or a child does not revoke what was minted from it. Revoke the whole chain
  (`with_children`, or the box on the inventory page) unless you know the children must keep
  working; the inventory shows every child under its root with `ancestor_revoked`.
- A plan change reaches credentials issued afterwards. Tokens already issued keep their scopes
  until they expire or are revoked; the change's answer counts them. If a scope must stop working
  now, revoke the tokens that carry it.
- Settings belong to the team that owns their namespace (the key's first word). Write only in your
  namespaces; the console refuses the rest. A key nobody reads does nothing: before you record a
  new key for a behaviour, find the code that reads it.
- The console's policy page reads; it never pushes. An emergency policy change is
  `gatectl policy push` under runbook `incident-response.md`, and the next release pulls it
  (runbook `policy-deploy.md`).

## Running it

- Production runs the console with an operator file (`GK_CONSOLE_OPERATORS`) that the platform
  team keeps. Each entry is one person or one team's automation, with only the capabilities and
  namespaces its work needs. Tokens are handed to their holders directly; the file holds their
  SHA-256 only (`gk-console hash-token`).
- Someone leaves or a token is exposed: set `disabled = true` on the entry (or remove it) and
  restart the console the same day. A restart also ends every browser session.
- The development operator (no operator file) is for workstations: it can do everything, and the
  console refuses to serve it on anything but a loopback address.
- Point a console at a rehearsal copy (`PGDATABASE=gatekeep_rehearse`) read-only
  (`GK_CONSOLE_READ_ONLY=1`) unless the rehearsal is about a console write.
- `gk-console check` before a restart: it loads the configuration and the operator file, connects,
  and says whether the gateway's admin listener answers. A console that cannot reach the gateway
  still works; its writes then take business time from its own clock (ADR 0007), and the policy
  page leaves out the gateway's view.
- The console is not released with the gateway and is not in the release allowlist. Build it from
  the same commit as the gateway it runs beside (`cargo build -p gk-console`), so that both read the
  tables the same migrations made.
