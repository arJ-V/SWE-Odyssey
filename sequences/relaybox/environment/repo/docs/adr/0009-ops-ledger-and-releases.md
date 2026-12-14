# ADR 0009: The ops ledger, and releases as upgrades

Status: accepted (2025-11). Gate: C9-ops. Runbook: docs/runbooks/release.md.

## Context

Changes made by hand on one system (a stream deleted from a shell, rows fixed in psql) were missing
from the next system the release went to, and twice a hand fix was undone by a redeploy.

## Decision

**A release is an upgrade.** It is deployed with `relayctl deploy` on top of the system as the
previous release left it, and must work from there: on the previous release's rows, streams and
configuration. Nothing is changed by hand; what is not in the repository is not in the release.

**Deploy never drops a table, a stream or a consumer, and never rewrites data.** Migrations change
the schema only (db/README.md); seeds load reference data the code owns.

**The ops ledger.** A live change deploy cannot make is a step in `deploy/ops/NNNN_<name>.yaml`:

| `kind` | Does | Fields |
|---|---|---|
| `sql` | runs the SQL in one transaction | `sql` |
| `go` | runs an op registered in `internal/ops/registry.go`, through `relay-ops` | `op`, `args` |
| `nats.delete_stream` | deletes a JetStream stream | `stream` |

`relayctl deploy --component ops` applies the steps not yet applied, once each, in number order,
after the schema, and records each in `ops_applied`. A backfill or a repair of rows is an ops step,
never a migration. A stream leaves `deploy/nats/streams.yaml` only together with the step that
deletes it; `deploy/nats/streams.lock` remembers every stream a release shipped until such a step
exists (`relayctl nats lock`).

**Pruning.** Steps applied on every system are pruned from the tree; their numbers are never
reused, and `relayctl ops list` shows the full ledger of a system. Deploy refuses a step whose
number is at or below the highest applied one.

**Rehearsal.** `relayctl deploy --rehearse <git ref>` makes the scratch database `relay_rehearse` again
as a copy of production (`relay_production`, the snapshot every system restores), deploys the
release at `<ref>` to it and to an empty scratch NATS account, then upgrades both to the working
tree, exactly as a real release would.

## Consequences

Every system that receives a release ends in the same state. Fixing data means writing a step that
works on every system, not just the one in front of you.
