# sy-ops

Runs one registered operation of `internal/ops`: the code behind a `go` step of the ledger (ADR
0005), for changes to live state that need more than SQL or an admin call.

```
sy-ops list                         # the registered operations, with what each does
sy-ops <operation> [args...]        # what deploy runs for a go step
```

| | |
|---|---|
| Kind | a command; deploy builds it from the tree being deployed and runs it for each pending `go` step |
| Reads, writes | whatever its operation does, with the deploy's identity: Postgres, the cluster, the registry, the directory |
| Code | `cmd/sy-ops/main.go`, `internal/ops/` (one file per operation, `ops.go` for the registry) |

## How deploy runs a step

For a `go` step, deploy's `ops` component builds `cmd/sy-ops` from the tree it deploys into
`build/`, and runs `sy-ops <op> <args...>` with `SY_REPO` (the tree) and `SY_OPS_STEP` (the step's
name), its output going into deploy's. The step is recorded in `ops_applied` only when the
operation exits 0; a failed operation leaves nothing recorded and stops the deploy, and the next
deploy runs it again (release.md: fix forward). An operation is therefore written to be run
again after a failure part way, and to run against the previous release's state (ADR 0005, point
6).

`sy-ops` gets an `ops.Env`: the repository root, the step's name, a log, a Postgres pool, a
producer client and its admin client, the registry and its writer cache, and the store
directory. It goes through `procs.Main` (ADR 0017), so it logs JSON with `service` `sy-ops`, and
warns that it has no entry in `deploy/services.yaml`.

## The operations

`sy-ops list` is the list. Each operation is registered in an `init` of its own file with a
kebab-case name and a one-line description (`ops.Register`); `TestEveryGoStepNamesARegisteredOperation`
(`internal/ops`) and the ledger lint (ADR 0024) check that every `go` step of `deploy/ops/` names
one.

## Writing one

- Read records by partition and offset (`kgo.ConsumePartitions`), never in a consumer group: an
  operation must not move a group's offsets except as its step says (ADR 0027, point 5).
- Write rows through `pkg/pg`, in transactions sized so that a failure part way leaves something
  the next run can finish (ADR 0020).
- Print what it did to `env.Out` (deploy shows it), with counts; a reviewer of the rehearsal reads
  it.
- Names come from `pkg/topics` (`topics.Topic`, `topics.Group`), so a rehearsal runs it in the
  sandbox's namespace.
