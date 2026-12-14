# streamctl

`bin/streamctl` is the team's one tool for the cluster, the registry, the database, the ledger and
the processes (section 7 of the design; ADR 0005, 0006, 0009). This page is its reference: what
each command reads or changes, how to read its output, and which runbook starts from it. The
other runbooks say *when* to run what; this one says *what you are looking at*.

`streamctl help` lists every command with a one-line summary. The code is `internal/streamctl/`,
one file per area; `cmd/streamctl/main.go` only calls `streamctl.Main`.

## Running it

- `bin/streamctl` builds `build/streamctl` from the tree when a Go file, `go.mod` or a YAML file
  under `cmd/`, `internal/`, `pkg/` or `gen/` is newer than the binary, then runs it. The first run
  after a change takes a few seconds. `streamctl gen` runs the generator directly, so it works
  while the tree does not build against stale generated code (ADR 0016).
- **Repository.** Commands that read the repository (topics, services, the ledger, schemas) use
  `--repo DIR`, else `SY_REPO`, else the enclosing directory whose `go.mod` is `module streamyard`.
  `--repo` is accepted before the command or among its flags.
- **Identity.** Kafka, the registry and Postgres are reached with the issued identity: the
  variables `KAFKA_BROKERS`, `KAFKA_USER`, `SR_URL`, `PG*`, or the file `SY_CREDENTIALS` names.
  `streamctl doctor` shows which identity is in use. Nothing streamctl prints contains a password.
- **Namespaces.** With `SY_NAMESPACE=sbxN` (a sandbox, ADR 0006) every topic, group and owned
  subject is resolved in the namespace: you type logical names (`orders.v2`, `orders-sink`) and
  streamctl adds the prefix. Output shows logical names too. `streamctl sandbox create` prints the
  line that sets the namespace and the sandbox's database.
- **Exit codes.** 0 done; 1 failed, or found what the command checks for (a sink that disagrees,
  a failing doctor check, a `--wait` that ran out, `--check` problems); 2 used wrongly, with
  `streamctl <command>: <what>` on standard error and nothing on standard output.
- **Output.** Tables have a header line and one row per item, for people. A script should use
  what is meant for it: exit codes, `lag --wait`, `finance-status --check`, `groups report --json`
  (the machine-readable form of the consumer views). Existing columns are not renamed or reordered,
  since runbooks and graders read them; new information goes in new columns at the end or in new
  subcommands.

## Commands by area

| Area | Commands | Writes? |
|---|---|---|
| Environment | `doctor`, `status`, `up`, `down`, `alerts` | `up`/`down` start and stop processes |
| Releases | `deploy`, `verify`, `gen`, `check-schemas`, `db sum`, `ops list\|lint\|plan` | `deploy` changes the environment; `gen`, `db sum` write files |
| Registry | `schemas list\|show\|id\|diff\|history` | no |
| Topics | `topics list\|describe\|show`, `inspect` | no |
| Consumers | `groups list\|describe\|lag\|report`, `lag`, `replay`, `verify-sink` | `replay` moves offsets and writes `replay_audit` |
| Dead letters | `inspect-dlq`, `dlq stats`, `dlq redrive` | `redrive` produces to origin topics |
| Data | `stores list`, `warehouses list`, `finance export`, `finance-status` | `finance export` writes a run and a file |
| Development | `sandbox create\|drop\|list`, `produce`, `dev seed`, `completion` | sandboxes only |

The "no" rows are safe at any time, in any environment: they never join a group or move an offset.

## doctor

```
bin/streamctl doctor [--only repo,identity,cluster,registry,database,processes] [--verbose]
```

Is this environment fit to work in? Doctor checks, in order:

| Area | Checks |
|---|---|
| `repo` | the repository is streamyard's; `topics/topics.yaml`, `deploy/services.yaml`, `deploy/dlq.yaml` and `deploy/ops/` load; every service that dead-letters has its topic registered (ADR 0003); the ledger lints (`ops lint`, ADR 0024); `db/migrations.sum` and `schemas/registry.lock` match their files; our contracts keep their history (`schemas history`, ADR 0025); `deploy/alerts.yaml` loads (ADR 0022); `sy-gate` is installed; every service has a binary in `build/` newer than every source |
| `identity` | the credentials load, which user they name, and the namespace; whether that user holds what each service needs on the cluster (ADR 0023) |
| `cluster` | the brokers answer; every declared topic and dead-letter topic exists with its declared partition count; retired topics are gone; topics on the cluster that the repository does not declare (other teams', usually); live sandboxes against the limit |
| `registry` | the registry answers; every version in `schemas/` is registered, and registered as written |
| `database` | Postgres answers; every migration is applied with the checksum of its file; the ledger has no pending or refused step; services paused by a ledger step |
| `processes` | every replica started by `up`: running, or exited; how many WARN and ERROR lines the end of its log has (`--verbose`: the last of each); processes still running for a service `deploy/services.yaml` no longer has |

Each line is `ok`, `WARN` or `FAIL`, the check, what it found and, for a problem, what to run.
Doctor exits 1 when any check fails. A warning is something you may mean (a new version not yet
registered while you work on it, a paused service) and never changes the exit code.

```
ok   migrations         31 file(s), db/migrations.sum current
WARN schemas            not registered yet: payments.v1-value v5 (streamctl deploy --component schemas registers them)
WARN build              older than internal/payments/sink.go: sy-payments (streamctl deploy --component build)
FAIL topics             refunds.v1 has 4 partitions, 3 declared (deploy never changes a partition count)
```

Doctor looks at the environment, not at the data (positions are `lag`, letters `dlq stats`, a
sink's contents `verify-sink`), and changes nothing: its registry check never registers a version
or sets a compatibility level. Run it at the start of a session, after `sandbox create`, and when a
command fails in a way that suggests the environment rather than the code.

## lag

```
bin/streamctl lag [GROUP...] [--all]
bin/streamctl lag [GROUP...] --watch 30s
bin/streamctl lag [GROUP...] --wait 5m [--max N]
```

How far behind the consumer groups are. Without groups it reads every group of
`deploy/services.yaml` (in the namespace); `--all` adds every other group of the namespace on the
cluster.

The default is one row per group:

| Column | Meaning |
|---|---|
| `SERVICE`, `GROUP` | the service that owns the group, `-` for a group no service declares |
| `STATE`, `MEMBERS` | the group as the broker describes it: `Stable` with members while the service runs, `Empty` when nothing is consuming, `Dead` for a group with no offsets at all |
| `LAG` | offsets still to read, summed over the partitions of every topic the group has offsets on or its service consumes |
| `BEHIND` | partitions with lag, of all of them |
| `OLDEST UNREAD (broker)` | the broker timestamp of the first record the group has not read, on any partition |
| `BACKLOG SPAN` | from that record to the newest record of a partition with lag: how much broker time the backlog covers |

Times are broker times (when the record was written), not event times; they say how old the
backlog is on the log, not what it is about.

`--watch D` samples twice, D apart, and shows what each group read and what was written meanwhile
(records per second), an estimate of when it catches up (`never` when it reads no faster than the
topic grows) and the partitions with lag whose position did not move at all. A partition that does
not move while the others do is partition-stall.md; every partition slow is consumer-lag.md.

`--wait D` polls every two seconds until every selected group has at most `--max` lag (default 0),
prints the table and exits 0; if D passes first it prints the table, says which groups are still
behind and exits 1. Use it in scripts and checks that need a consumer to finish, instead of a loop
of `sleep` and `groups lag`:

```
bin/streamctl up --only sy-payments
bin/streamctl lag payments-sink --wait 3m || exit 1
bin/streamctl verify-sink payments
```

**Positions.** A group's position on a partition is its committed offset. A transactional sink
(`consume.TxSink`, ADR 0002) keeps its own offsets in `sink_offsets`, in the same transaction as
its rows, and resumes from them; it commits to Kafka afterwards, so the two can differ for a
moment, or for longer if a commit was lost. `lag` and `groups report` take the further of the two.
Without the database they use Kafka's alone and say so.

## groups report

```
bin/streamctl groups report [GROUP...] [--all] [--topic T] [--json]
```

Every partition of one or more groups (the same selection as `lag`) in one table. `groups
describe GROUP` is the short form for one group, kept as it is for the runbooks and scripts that
read it.

```
group payments-sink (sy-payments): Stable, 2 member(s)
TOPIC        PART  COMMITTED  SINK  LOG START  END    LAG  MEMBER            LAST READ (broker)    NEWEST (broker)       BEHIND  METADATA
payments.v1  0     8812       -     0          8812   0    kgo-5c1d07e2-91  2026-06-09T12:41:07Z  2026-06-09T12:41:07Z  0s      -
payments.v1  1     8790       -     0          8803   13   kgo-a84f3b60-0c  2026-06-09T12:40:12Z  2026-06-09T12:41:05Z  53s     -
total lag 13; 1 of 2 partition(s) behind
```

| Column | Meaning |
|---|---|
| `COMMITTED` | the group's committed offset (Kafka), `-` if none |
| `SINK` | the transactional sink's next offset from `sink_offsets`, `-` if the group has no row |
| `LOG START`, `END` | the partition's first offset still on the log and its high watermark; `(gone)` for a topic that no longer exists |
| `LAG` | `END` minus the position (see `lag`) |
| `MEMBER` | the member assigned the partition (the start of its member id; `groups describe` lists each member's id, client and host), `-` when none is |
| `LAST READ (broker)` | the broker time of the last record the group read (the one before its position) |
| `NEWEST (broker)` | the broker time of the newest record on the partition |
| `BEHIND` | the difference between the two, `all` when the group has read nothing |
| `METADATA` | the commit's metadata: the ledger step that sought the group (`group.seek`, ADR 0005) or `replay` for `streamctl replay`, `-` for a consumer's own commit |

A row is flagged `(position before the log start)` when the group's position is older than the
oldest record left: the next read starts at the log start, and what was between is gone. A note
follows the table for each partition whose `SINK` and `COMMITTED` differ.

`--json` prints the same views as a list of `{group, service, state, members, partitions: [{topic,
partition, committed, sink_offset, sink_updated_at, log_start, end, gone, member, metadata,
last_consumed, head}]}`; offsets are -1 where the table shows `-`.

## topics show

```
bin/streamctl topics show TOPIC [--all-configs]
```

One topic in full. `topics describe` (configs set on the topic, then offsets) stays as it is;
`show` answers retention, compaction and ownership questions:

- **declared**: what `topics/topics.yaml` (or `deploy/dlq.yaml`, for a dead-letter topic) says:
  partitions, key, value subject, owner, and whether deploy manages it (ADR 0008). A topic of
  another team is declared `managed: false` and deploy never changes it.
- **cleanup**: the cleanup policy in words: how long records are kept, by time and by size per
  partition; for a compacted topic, that only the latest record per key survives cleaning and when
  tombstones go; when segments roll (cleanup never touches the open segment, so a short retention
  on a quiet topic still keeps up to a segment's worth).
- **configs**: the configs that matter for those questions (every config with `--all-configs`),
  each with where its value comes from: `topic` (set on the topic), `broker`, `broker (dynamic)` or
  `default`, and the value the repository declares for it.
- **drift**: for a topic deploy manages, every declared config whose live value differs. Deploy's
  `topics` component puts declared configs back; a drift line means someone changed the topic by
  hand since the last deploy (a `topic.config` ledger step is how a change is made to last).
- **partitions**: leader, replicas and in-sync replicas, start and end offsets, the count of
  records between them (`OFFSETS` on a compacted topic, where the two differ), size on disk, and
  the broker times of the first and last record still on the log.
- **groups** of the namespace with committed offsets on the topic, with their lag.

## schemas diff

```
bin/streamctl schemas diff SUBJECT
bin/streamctl schemas diff FROM TO
```

What changed between schemas, and whether data written with one can be read with the other.
`schemas diff SUBJECT` walks the subject's registered versions in order, each against the one
before. With two arguments, each is one of:

| Form | Schema |
|---|---|
| `SUBJECT` | the subject's latest registered version |
| `SUBJECT@N` | version N |
| `id:N` | the schema with global id N (`streamctl schemas id N` says which subjects use it) |
| `path/to/file.avsc` | a file: a version you are writing, or a reader in `schemas/consumers/` |

```
--- payments.v1-value v3 (id <n>)
+++ schemas/payments.v1-value/v5.avsc
record sy.payments.Payment
  ~ field card_scheme renamed card_network (alias)
  + field terminal_id: string, no default
enum sy.payments.PaymentMethod
  + symbol GIFT_CARD
the new reads data written with the old (backward): no: ...
the old reads data written with the new (forward):  no: ...
```

Changes are listed per named type (record, enum, fixed): fields added (`+`) and removed (`-`)
with their type and default, a field's type, default, doc or aliases changed (`~`), a field
renamed through an alias, enum symbols added and removed, an enum's default, a fixed type's size.
Field types are written compactly: `[null, string]` for a union, `array<T>`, `long(timestamp-millis)`
for a logical type, a named type by its full name (its own changes are listed under it).

The last two lines are Avro schema resolution, exactly as `codec.Reader` applies it: whether a
reader with the new schema resolves data written with the old one, and the reverse. Read them
against the rules:

- an owned subject is FULL (ADR 0001): both lines must say `yes` for every new version, or the
  registry refuses it at deploy. A field needs a default, and an enum gains a symbol only after a
  version that gives the enum a default (H1e);
- a reader of another team's topic (`schemas/consumers/<subject>.reader.avsc`) is what our
  consumer resolves *every* writer version with. Compare it with each of them,
  `schemas diff <subject>@N schemas/consumers/<subject>.reader.avsc`, and the backward line must
  say `yes` for all; `check-schemas --reader` is the same check as a pass or a failure over every
  version at once.

In a sandbox, an owned subject registered under the namespace (`sbxN.<subject>`) is the one read;
otherwise the plain subject is. `schemas diff` only reads the registry.

## dlq stats

```
bin/streamctl dlq stats [GROUP...] [--by reason|origin|consumer|day|error|range]
```

Counts of a group's dead letters (every group of `deploy/dlq.yaml` without arguments), where
`inspect-dlq` lists the letters themselves:

```
dlq.payments-sink: 14 letter(s) (envelope v2 12, envelope v1 2), dead from 2026-05-02T08:11:40Z to 2026-06-08T19:02:13Z
  indexed   14 of 14 in dead_letters
  reason    invalid 14
  origin    payments.v1/3 6, payments.v1/0 5, payments.v1/5 3
  consumer  sy-payments 14
```

- `indexed` compares the topic with sy-audit's index (`dead_letters`, what the API serves). Fewer
  indexed than on the topic means sy-audit is behind or stopped (`lag audit-indexer`); more means
  letters left the topic (deleted with it, or past retention) while the index kept them.
- `--by KEY` gives a table instead: each value with its count and first and last `dead_at`. `--by
  error` groups letters that failed the same way: words with a digit in them (ids, numbers, times)
  become `N` and quoted values `"…"`, so `order O-40112: line 3 has quantity 0` and `order
  O-40977: line 1 has quantity 0` count together as `order N: line N has quantity N`.
- `--by range` lists the runs of consecutive origin offsets the letters cover, per origin
  partition, with their reasons (`payments.v1/3@1180-1184 (invalid 5)`): what a redrive or a replay
  of them would have to cover.
- Records on a dead-letter topic without envelope headers are counted apart; they were not
  written by `pkg/dlq` (ADR 0003), and `inspect-dlq` shows them.

Then dead-letter-triage.md: `inspect-dlq --reason R` for the letters behind a count, `inspect
<origin> --partition P --offset O --decode` for one record, `dlq redrive` once the cause is fixed.

## finance-status

```
bin/streamctl finance-status [--day D | --from D --to D] [--runs] [--check]
```

The finance export's runs (ADR 0011), by day: how many runs the day has had, the latest one's id,
time, order and refund counts, and whether its file is in the export directory (`SY_EXPORT_DIR`,
default `var/exports/`) with the checksum the run recorded. Without days it shows the latest 14
days that have runs. `--runs` lists the superseded runs of each day under it. `--check` exits 1
when a day's latest file is missing or changed, for a script that is about to hand files over.

| File state | Meaning |
|---|---|
| `ok <path>` | the file is there and unchanged |
| `not in <dir>` | the run was made elsewhere (another workstation, the deployed export job); the row is the record |
| `changed since the run (checksum differs)` | the file was edited or overwritten after the run: export the day again rather than send it |
| `no file recorded` | the run failed after recording its row |

Finance takes the latest run of each day; a re-export is finance-re-export.md.

## ops lint, ops plan

```
bin/streamctl ops lint
bin/streamctl ops plan
```

`ops lint` checks every step of `deploy/ops/` against the tree (ledger-review.md: its errors and
warnings, one per line, and exit 1 on an error). `ops plan` reads what this environment has applied
(`ops_applied`, `schema_migrations`, in one snapshot) and prints what the next `deploy` would run,
in order: pending pre-phase steps, pending migrations, the other pending steps. Neither changes
anything.

## schemas history

```
bin/streamctl schemas history [SUBJECT...]
```

Our subjects' versions under `schemas/`, each checked against the one before at FULL, with the enum
rule (ADR 0001 rule 5, ADR 0025): one line per subject and each problem under it; exit 1 when there
is one. Offline: no registry, and no other team's subject.

## alerts

```
bin/streamctl alerts
bin/streamctl alerts --scrape http://127.0.0.1:9101/metrics [--over 30s]
```

Without `--scrape`, `deploy/alerts.yaml` loaded and checked as `go test ./pkg/metrics` checks it,
one line per alert. With it, a process's endpoint (`SY_METRICS_ADDR`, set in its entry's `env`) is
read twice, `--over` apart, and each alert's expression is evaluated over the two scrapes: `HOLDS`
and the series, or `ok`. The platform still waits the alert's `for` before it fires.

## completion

```
source <(bin/streamctl completion bash)       # or: completion zsh
```

Completes commands, subcommands, flags, and names: topics and dead-letter topics, groups,
services, subjects, verify-sink specs, deploy components, letter reasons. The names come from the
repository when the script is generated (`topics/topics.yaml`, `deploy/`, `schemas/`); generate
it again after adding a topic, a service or a subject. A command added to streamctl needs its
entry in `completions` (`internal/streamctl/completion.go`); a test fails without it.

## Adding a command

One file per area in `internal/streamctl/`, registered with `register(name, summary, run)`; a new
subcommand of an existing command with `extend(command, sub, usage, run)` from a file that sorts
after the command's own, so the command's other subcommands and output stay as they were. Names
go through `pkg/topics` (sandboxes, gate `C2-names`), values through `codec.Reader` (gate
`H1-decode-path`). Give it an entry in `completions` and a test of its columns on `consumetest`'s
cluster (`helpers_test.go`), since scripts and runbooks read them.
