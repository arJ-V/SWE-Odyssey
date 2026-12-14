# Runbook: reviewing a release's ops steps

For the author and the reviewer of a pull request that adds steps to `deploy/ops/` (ADR 0005,
0024). The release runbook (release.md) and the rehearsal (rehearsal.md) come after this; most of
what they would refuse can be found here first.

## 1. The tests

```
go test ./pkg/ledger ./internal/ops ./internal/deploy
```

- `TestTheRepositorysLedgerLoads`: every step parses and has a known kind and its fields.
- `TestTheRepositorysLedgerLints`: every step is checked against the tree it ships with (ADR 0024,
  point 2); the failure lists each error as `<step>: error: <what>`.
- `TestEveryGoStepNamesARegisteredOperation` (`internal/ops`): a `go` step's `op` is registered.
- `TestTheRepositorysMigrationsMatchTheirSum` (`internal/deploy`): migrations and their sum.

An error is fixed in the step or in the file it disagrees with, in the same pull request.
`bin/streamctl ops lint` prints the same findings, warnings included, one per line, and
`bin/streamctl doctor --only repo` sums them up in its `ledger lint` line.

## 2. The warnings, by hand

The lint's warnings are not failures; the reviewer reads the steps for them and the author says in
the pull request why each one that applies is fine:

- a `group.seek` of a group no service of `deploy/services.yaml` consumes with, or of a topic its
  service does not read; a `to_time` in the future (the group would skip everything up to then);
- a `topic.config` that `topics/topics.yaml` declares differently: the next deploy's `topics`
  component sets the declared value back, so the declaration changes in the same pull request or
  the step does not last;
- a `service.pause` with no later `service.resume` in the tree: the service stays down after the
  release, on purpose or not;
- an `UPDATE` or `DELETE` without `WHERE` in a `sql` step;
- a `registry.config` for a subject that is neither ours nor a declared topic's;
- a number that skips one; a description that would tell a reader of `streamctl ops list` nothing.

## 3. The order

A deploy runs, against what the environment has applied (`ops_applied`): pending `phase: pre`
steps, then pending migrations, then the other pending steps, each in number order
(`ledger.NewPlan`; the plan prints one line per step, `ledger.Summary`). `bin/streamctl ops plan`
prints it against the environment your credentials reach, without running anything:

```
deploy plan: 1 pre-phase step, 1 migration, 4 steps (after 0099_x, 99 steps applied)
  pre   0100_pause_preview                   service.pause    pause sy-preview (streamctl up will not start it)
  db    0057_preview_rebuilt.sql             migration
  post  0101_seek_preview                    group.seek       move group orders-preview on orders.v2 to the first offsets at or after 2026-09-01T00:00:00Z
  ...
```

Read it as the environment will run it:

- A step that needs a migration's column is a post step. A step that must fix data before a
  migration can apply (a constraint the old rows break) is `phase: pre`.
- A group is idle when it is sought or deleted: its service is stopped or paused by an earlier
  step, or not yet running in this release (`group.seek` refuses a group with members).
- What a step lands must land before the step that removes its source: a drain before a
  `topic.delete` (topic-retirement.md).
- The release is an upgrade (ADR 0005, point 6): every step runs on the state the previous
  release left, not on an empty database or an empty topic.

## 4. Numbers and names

- New steps take the next numbers after the highest applied step (`bin/streamctl ops list`), not
  after the highest file in the tree: applied steps are pruned from the tree after their release.
- The name says what the step does (`0101_seek_preview`), the `description` says why, in a
  sentence a reader of `ops list` understands a year later. It is recorded in `ops_applied`; an
  applied step's file is never edited.

## 5. What only the rehearsal can say

The lint reads the tree. Whether a group is idle now, whether a topic exists, how long a seek
takes to read back, what a `sql` step does to production's rows and how many: rehearse
(rehearsal.md), and read every `deploy:` line it prints. For a data repair, compare the sink with
its topic before and after in the rehearsal's sandbox (`verify-sink`).
