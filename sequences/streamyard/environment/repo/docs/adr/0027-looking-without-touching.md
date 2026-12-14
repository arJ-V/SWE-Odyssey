# ADR 0027: Looking without touching

Status: accepted (2026-04). Changelog at the end.

## Context

During an incident the first thing anyone does is look: at a group's offsets, at a record, at a
table. A tool that looks must never change what it looks at. Early versions of our tools did: a
"peek" script joined the consumer group it was inspecting and took a partition away from the
service for a rebalance; a schema check registered the version it was asked to compare. Both
happened in the middle of incidents, and both made them longer.

## Decision

1. **Reading is reading.** A command or operation that reports never:
   - joins a consumer group or commits an offset: it reads partitions directly, by offset
     (`kgo.ConsumePartitions`), and positions come from the admin API;
   - registers a schema or sets a compatibility level;
   - creates, alters or deletes a topic;
   - writes a table, including tables that look like bookkeeping.
   `streamctl inspect`, `inspect-dlq`, `verify-sink`, `lag`, `groups`, `topics`, `schemas`,
   `dlq stats`, `doctor`, `status`, `finance-status`, `ops list`, `stores` and `warehouses` are
   such commands, and so are `sy-finance-export`'s `--check`, `--show` and `--diff`. The read API
   (ADR 0010) is read-only by construction.
2. **Writing is named.** The commands that change something say so in their help line and in
   docs/runbooks/streamctl.md, and each leaves a record:

   | Command | Changes | Record |
   |---|---|---|
   | `deploy` | the environment, component by component | `ops_applied`, the registry's versions, `deploy:` lines |
   | `replay` | a group's offsets | `replay_audit`, the commit metadata `replay` |
   | `dlq redrive` | produces letters back to their origin topic | the records themselves (`--dry-run` first) |
   | `finance export` | a run and its file | `finance_export_runs` |
   | `sandbox create` / `drop` | a sandbox's database, topics, groups | `sandbox list` |
   | `produce`, `dev seed` | a sandbox's topic or database (refused without a namespace) | the sandbox |
   | `up` / `down` | processes on this host | `var/run/[<namespace>/]`, `var/log/[<namespace>/]` |
   | `gen`, `db sum` | files of the tree | the diff |

3. **Moving a production group is a release.** A group's committed offsets in the deployed
   environment change only through the consumers themselves, a `group.seek` ledger step, or
   `streamctl replay` with a note (ADR 0005, 0009, 0014). No tool offers another way, and nobody
   uses `rpk group seek` against a production group.
4. **New commands keep to it.** A new reporting command reads through `pkg/topics` names and
   `codec.Reader` (ADR 0006, 0001) and is checked against point 1 in review; a write gets a row in
   the table above and a record. The tests of a command's output (`internal/streamctl`) pin its
   columns, so scripts and runbooks that read it keep working.
5. **Operations read the same way.** An operation of `internal/ops` that needs records reads
   partitions by offset, like the tools, and writes only what its ledger step says it writes.

## Consequences

- Any reporting command is safe to run during an incident, in any environment, by anyone with the
  identity.
- Some reports are slower than a group's own view would be (they read partitions directly); `lag`
  and `groups report` bound what they read.

## Changelog

- 2026-04: first version.
- 2026-08: the reports added in that release (`lag`, `groups report`, `topics show`, `schemas
  diff`, `dlq stats`, `doctor`, `finance-status`) listed under point 1.
