# ADR 0019: Tests

Status: accepted (2026-04). Changelog at the end.

## Context

Our bugs are rarely in arithmetic; they are around a record: a commit before the write, a
rebalance mid-batch, a writer version nobody thought of, a step that worked on an empty database.
A suite that needs a broker to say anything is not run; one that never touches one misses most of
this. We need layers, and the fast one must be the one everyone runs.

## Decision

1. **`go test ./...` is offline and fast.** It needs no broker, no registry and no database, and
   runs in well under two minutes on a workstation (about a quarter of that today). It is part of
   every release (docs/runbooks/release.md) and of every change.
2. **Consumers are tested on franz-go's in-memory cluster** through `pkg/consume/consumetest`
   (ADR 0002): produce, start, wait for commits, hold a handler, rebalance with a second member,
   cancel to crash. A dead-letter topic, a compacted topic, group state and seeded offsets are all
   available there (`Cluster`, `DLQ`, `Letters`, `Seed`, `StartMember`, `WaitState`). A test
   that needs a registry uses an in-process fake of its HTTP API.
3. **Postgres tests carry the `integration` build tag** and run with
   `go test -tags integration ./...` when `PGHOST` and `PGDATABASE` name a database the test may
   write to. Each test builds its own schema from `db/migrations` in order, so it tests the tree's
   migrations, and drops it afterwards. Without `PGHOST` they skip. They never open the
   process pool (`pg.Open`), which would read the issued credentials.
4. **The repository checks itself.** Some tests read the tree, not a fixture, and fail when the
   repository's files disagree with each other. They are the cheapest review we have:

   | Test | Fails when |
   |---|---|
   | `pkg/registry` `TestTheRepositorysLockIsCurrent` | a schema file and `schemas/registry.lock` disagree |
   | `pkg/registry` `TestTheRepositorysContractsKeepTheirHistory` | an owned subject's versions are not FULL one to the next (ADR 0025) |
   | `internal/codegen` `TestTheGeneratedPackagesAreCurrent` | `gen/avro` is not what `streamctl gen` writes |
   | `internal/deploy` `TestTheRepositorysMigrationsMatchTheirSum` | migrations are misnumbered or `db/migrations.sum` is stale |
   | `pkg/ledger` `TestTheRepositorysLedgerLoads`, `TestTheRepositorysLedgerLints` | an ops step does not parse, or names something the tree does not have (ADR 0024) |
   | `pkg/topics` `TestTheRepositorysCatalogAndServices` | a service consumes an undeclared or retired topic |
   | `pkg/dlq` `TestTheRepositorysRegistryCoversEveryDeadLetteringService` | a service with `dlq: true` has no entry in `deploy/dlq.yaml` |
   | `internal/procs` `TestEveryServiceEntryIsRunnable` | a service has no `cmd/<name>/main.go` |
   | `internal/ops` `TestEveryGoStepNamesARegisteredOperation` | a `go` step names an operation `internal/ops` does not register |
   | `internal/verifysink` `TestEverySpecIsWhole` | a verify-sink spec names an undeclared topic, a group no service runs, or an unknown projector |
   | `pkg/metrics` `TestTheRepositorysAlertsAreValid` | an alert does not parse or has no runbook |
   | `pkg/kafkax` `TestEverySettingTheCodeReadsIsDocumented` | code reads an `SY_` setting `deploy/env/streamyard.env` does not list (ADR 0026) |
   | `internal/streamctl` `TestEveryCommandCompletes` | a streamctl command has no completion entry |

   When one fails, fix the file it names, not the test.
5. **Sandboxes are the third layer** (ADR 0006): the real topics, writer versions and offsets,
   with the real processes. A change to a sink is tried there before it is released, with
   `verify-sink` before and after, and a replay of a range to prove the sink lands it once.
6. **Tests that read the environment set it.** Settings are read once per process in places
   (the credentials file), so a test sets what it needs with `t.Setenv` and never assumes a
   variable is unset; a workstation has the issued credentials in its environment.

## Consequences

- A change that breaks a rule another file depends on fails in `go test`, before review, without
  any infrastructure.
- The integration layer is run by whoever changes SQL, and in the release rehearsal's sandbox;
  it is not run on every save.
- A test of a sink's commit behaviour is a few dozen lines on `consumetest`, so there is no excuse
  to leave one out.

## Changelog

- 2026-04: first version.
- 2026-07: the repository checks of point 4 listed here; the ledger lint and contract history
  joined in 2026-09.
