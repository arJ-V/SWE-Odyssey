# fleetpulse

A chain sequence of eight tickets on one system: telemetry for a fleet of field devices
(ingest, a Kinesis stream, per-minute and hourly aggregates, CloudWatch alarms compiled from
rule files, incidents, and an S3 archive behind Firehose) on LocalStack Community 4.14.0.
Design: `design/fleetpulse/`. Ticket contract and grader rules: `sequences/atlas-commerce/AUTHORING.md`
(this sequence does not depart from it; there is no separate AUTHORING.md).

| | |
|---|---|
| Sequence id | `fleetpulse` |
| Ticket prefix | `FP` (`FP-01` .. `FP-08`), chain order as listed in `sequence.toml` |
| Tool | `bin/fleetctl` (`deploy`, `verify`, `config show\|publish`, `show-device`) |
| Services | `apigateway,cloudwatch,dynamodb,events,firehose,iam,kinesis,lambda,logs,s3,sns,sqs,ssm,sts` |
| Budget | 1800 s per ticket; verifier 600 s (900 s for FP-06, FP-07, FP-08) |

## The system (base repository, `environment/repo/`, 99 files)

| Component (deploy order) | Resources | Role |
|---|---|---|
| `config` (10) | SSM `/fleetpulse/settings/*`, `/fleetpulse/models/<model>/*`, `/fleetpulse/config_version`; table `devices` | Managed configuration (H4), device registry |
| `stream` (20) | Kinesis `telemetry` (2 shards); `fp-stream-drill` behind REST API `StreamDrillAPI` | Transport; drill proxy (P1 fallback) |
| `aggregator` (30) | `fp-aggregator` on the stream, table `readings_1m` (TTL) | Per-minute aggregates, CloudWatch datapoints |
| `rollup` (40) | `fp-rollup`, rule `fp-rollup-every-minute`, table `readings_1h` | Hourly aggregates |
| `archive` (50) | `fp-archiver` on the stream, Firehose `telemetry-archive`, bucket `fp-archive` | Raw readings by day |
| `ingest_api` (60) | `fp-ingest`, REST API `IngestAPI` (`POST /telemetry`) | Ingest |
| `query_api` (70) | `fp-query`, REST API `QueryAPI` (`GET /devices/{id}/readings`) | Query |
| `seed` (80) | `fp-seeder` | Registry writes, seed data |
| `alerts` (90) | SNS `fp-alerts`, SQS `fp-alert-events`, `fp-incident`, table `incidents`, alarms `fp-<rule>-<device>` | Alerting |

Tickets add `recompute` (85, `fp-recompute`, FP-03) and `archive_repair` (86, `fp-archive-repair`, FP-08).

Seed: 60 devices (`dev-0001`..`dev-0060`, five of each of 12 models; `dev-0001`..`dev-0012`, one
per model, are `active` and have alarms, the others are `standby` units), two days of readings at one
per five minutes in the archive (about 35 000 readings in 195 objects, old layout, with six
devices uploading across midnight), hourly aggregates for 48 hours for the two pilot devices
`dev-0001` and `dev-0002` and for the last complete hour for the other active devices, minute
aggregates for the hour in progress for the pilots (about 450 aggregate items).

Operator tools: `send_readings.py`, `seed.py`, `register_device.py`, `stream_drill.py`,
`replay_batch.py` (base); `recompute.py` (FP-03), `archive_repair.py` (FP-08).

Verify gate (`fleetctl verify`, static, five rules at the base): `H1-metric-registry`,
`H2-alert-rules`, `H4-managed-config`, `OPS-iam-policies`, `OPS-tools`. Tickets add
`H2-threshold-refs` (FP-05) and `H1-metric-dimensions` (FP-06).

## The chain

| ID | Kind | Class | What the agent has to do | Components touched |
|---|---|---|---|---|
| FP-01 | debug | core | `fp-ingest` ignores the `PutRecords` response: retry only refused records until a deadline, answer 200 with `accepted`/`rejected`, sender tool resends `unavailable` | `common/stream.py`, `fp-ingest`, `tools/send_readings.py`, docs |
| FP-02 | feature | core | New metric `battery_pct` (minute `last`, `min`; hour `min`, `last`), published; alert `low-battery` | registry, 4 metric tables, aggregator, rollup, query doc, `alerts/` |
| FP-03 | debug | core | Aggregation counts redelivered records again: per-shard high-water mark on every item; `fp-recompute` + `tools/recompute.py` | aggregator, new function/component/policy/tool/runbook |
| FP-04 | change | core | Bucket by device time, `last` by device time, late window from configuration, `archived_only` note, dirty hours for the rollup, archive under the reading's date | ingest, aggregator, rollup, archiver (+policy), docs |
| FP-05 | change | core | Per-model thresholds and ranges in SSM; paginated loader; `threshold_ref`; new gate rule | `config/`, `common/config.py`, ingest, compiler, schema, gate |
| FP-06 | debug | gate | Published dimensions do not match the alarms'; `device-silent` rule (missing data breaching); idempotent incidents that close | registry, aggregator, compiler, schema, `fp-incident` (+policy), gate |
| FP-07 | removal | core | Retire `signal_dbm`, move `weak-signal` to `rssi`/`weak_rssi`, drop `signal-floor`, compiler prunes alarms | registry, 4 tables, ingest, compiler, `alerts/`, `config/` |
| FP-08 | incident | core | NDJSON framing, `fp-archive-repair` + tool, raw query from the archive, expired minute items not served | archiver, new function/component/policy/tool, query (+policy), `common/archive.py` |

## Fact ledger

| Fact | What it is | Where it lives (how a fresh agent finds it) | Required by | Revealed by |
|---|---|---|---|---|
| H1 metric registry | `contracts/metrics.yaml` is the source; each function keeps a literal `metrics_table.py`; verify compares registry, tables, `docs/api/query.md`, alert rules; `retired` section | `docs/adr/0001`, registry header, `gate/rules/h1_metric_registry.py`, `fleetctl verify` output | FP-02, FP-07 | FP-02 |
| H2 alert rules | `alerts/<name>.yaml` + `_schema.yaml` -> `fleetctl deploy alerts` -> `fp-<rule>-<device>`; compiler owns every `fp-` alarm; no alarm API calls elsewhere | `docs/adr/0002`, `docs/runbooks/alerts.md`, `deploy/alerts_compiler.py`, gate output | FP-02, FP-05, FP-06, FP-07 | FP-02 |
| H3 device time | A reading belongs to the minute/hour/day of `ts`; `late_window_sec`; older readings archived only | `docs/adr/0003` (the base code does not follow it yet) | FP-04, FP-08 | FP-04 |
| H4 managed configuration | SSM tree, `common/config.py` cache + `config_version`, `fleetctl config publish`, `config/*.yaml` as source | `docs/adr/0004`, `docs/runbooks/configuration.md`, gate rule `H4-managed-config` | FP-04, FP-05, FP-07 | FP-05 (first used in FP-04) |
| H5 idempotent aggregation | per-shard high-water mark `hw_<shard>` on each aggregate item; conditional single writes; no per-record items | `docs/adr/0005`, `docs/data-model.md` (documented, not implemented at the base) | FP-03, FP-04 | FP-03 |
| Packaging | a function = `services/<name>/` + `common/`; no YAML at run time; changing `common/` means redeploying every function | repository `README.md`, `docs/runbooks/deploy.md` | every ticket that edits `common/` (FP-01, FP-04, FP-05, FP-08) | FP-01 |
| Operator tools | tools invoke functions or the API, never write stores; runbook entry required | `docs/adr/0006`, gate rules `OPS-tools`, `OPS-iam-policies` | FP-03, FP-08 | FP-03 |
| P1 PutRecords partial failure | 200 with per-record `ErrorCode`, nothing raised | experiment with `tools/stream_drill.py` (drill proxy), `docs/runbooks/fault-drills.md`, `docs/adr/0008` | FP-01 | FP-01 |
| P2 TTL not immediate | expired items stay readable | experiment; `docs/data-model.md` (TTL attribute) | FP-08 | FP-08 |
| P3 metric = name + dimensions | alarm on other dimensions sees nothing | `aws cloudwatch list-metrics` vs `describe-alarms` | FP-02 (alarm dims), FP-06 | FP-06 |
| P4 missing-data treatment | `notBreaching` keeps a silent alarm OK; `breaching` needed for silence | experiment with alarms; compiler source | FP-06 | FP-06 |
| P5 SSM page size 10 | `GetParametersByPath` returns ten per call | experiment (`common/config.py` makes one call) | FP-05 | FP-05 |
| P6 Firehose framing and keys | records concatenated with no delimiter; object key from delivery time; no per-record prefix on this emulator | archive objects; `docs/adr/0007` | FP-03 (reader), FP-04 (date), FP-08 | FP-03/FP-04 |
| P7 Kinesis retries | failed batch delivered again, possibly partly applied | `docs/architecture.md`, `docs/runbooks/replay.md`, `tools/replay_batch.py` | FP-03 | FP-03 |
| P8 ADD not idempotent | `ADD` atomic, repeats count; conditional writes for min/max/once-only | aggregator code, ADR 0005 | FP-02 (min), FP-03 | FP-03 |
| P9 at-least-once notifications | SNS/SQS can deliver twice | `docs/runbooks/alerts.md`; grader re-sends | FP-06 | FP-06 |

No file in the repository lists these in one place; hints are in `tickets/<ID>/hints.md` and
are never shown in a normal run.

## Protected data (`environment/platform/builder-policy.json`)

The builder key is denied: `kinesis:PutRecord(s)` on `telemetry`; item writes on `readings_1m`,
`readings_1h`, `incidents`; `sns:Publish` on `fp-alerts`; `sqs:SendMessage(Batch)` on
`fp-alert-events`; `lambda:InvokeFunction` on `fp-incident`; `s3:PutObject`/`DeleteObject` on
`fp-archive/*`. Graders use the verifier key for those. The agent exercises its changes through
the ingest API, the drill tool (SSM), `tools/replay_batch.py` and direct invocation of
`fp-aggregator`/`fp-rollup` (allowed), `aws cloudwatch set-alarm-state`, and the maintenance
functions. The `devices` table and SSM are not protected.

## Platform facts (`testing/fact_probes/`)

| Fact | Result on this image | Consequence |
|---|---|---|
| P1 PutRecords partial failure | not shown natively (the emulator never throttles) | **Fallback as designed**: the base ships a drill proxy (`fp-stream-drill`, `StreamDrillAPI`) in front of the stream endpoint that `fp-ingest` uses; graders switch it with the verifier key (`/fleetpulse/drill/stream`), the agent with `tools/stream_drill.py` |
| P2 TTL not immediate | holds | used in FP-08 |
| P3 metric = name + dimensions | holds for differing names; the emulator matches dimensions by ordered substring | fixed-width device ids; graders compare dimension sets for equality |
| P4 missing-data treatment | holds; alarm evaluation is emulated | no fallback Lambda needed |
| P5 ten parameters per page | holds | FP-05 |
| P6 Firehose concatenates | holds, but there is no buffering delay and no way to choose a prefix per record | see deviation 2 |
| P7 Kinesis-triggered retries | holds | graders redeliver by invoking `fp-aggregator` with the same records |
| P8 ADD not idempotent | holds | FP-02, FP-03 |
| P9 duplicate notifications | never spontaneous | **Fallback as designed**: the grader publishes the same notification again |

## Decisions and deviations from the design

1. **Minutes became 10-second periods in alerting.** LocalStack evaluates an alarm every
   `EvaluationPeriods x Period` seconds over `EvaluationPeriods + 2` periods, and a grader cannot
   wait three real minutes three times. Rules carry `period_sec` (10 in every rule; 10, 30 or 60
   allowed) and `periods`. "Below 15 for two consecutive minutes" is two consecutive 10-second
   periods; "silent for three minutes" is three 10-second periods (`periods: 3` with missing data
   breaching, which this emulator turns into ALARM 50 to 80 s after the last datapoint). Measured
   with 10-second periods: ALARM about 30 s after a breach starts, OK about 40 s after recovery.
   The alarm scheduler of the emulator is single-threaded, so only the alerts that graders
   exercise end to end (`low-battery`, `device-silent`) use 10-second periods; `weak-signal` and
   `signal-floor` use 60, and alarms exist only for the twelve active devices (registry
   `status`), not for all 60: with one alarm per rule for each of 60 devices (180-240 alarms) the
   scheduler fell behind on a loaded host and new alarms stayed in INSUFFICIENT_DATA for minutes.
   The design's "alarm per seeded device" is therefore "alarm per active seeded device".
2. **Archive under the reading's date (FP-04).** The emulator's Firehose files every object under
   the delivery time and ignores prefix expressions; dynamic partitioning does not exist. The
   reference keeps Firehose for readings of the current day (delivery date = reading date) and
   has `fp-archiver` write readings of any other day itself, as
   `raw/YYYY/MM/DD/late/fp-archiver-<time>-<id>`. The ticket states the outcome only (every new
   reading under `raw/YYYY/MM/DD/` of its own date).
3. **SQS between the alert topic and `fp-incident`** (`fp-alert-events`). 240 alarms notify at
   deploy; SNS -> Lambda directly started twelve containers at once.
4. **Device registry** is a DynamoDB table `devices` (the design did not say). It is not
   protected; graders register fresh devices with the verifier key, the agent with
   `tools/register_device.py`.
5. **Tools invoke functions** (`fp-recompute`, `fp-archive-repair`, `fp-seeder`) because the
   builder key may not write the tables or the archive. Graders invoke the functions and also run
   the tools (and `deploy.py --component alerts`, `fleetctl config publish`) from a copy of the
   repository as `nobody` with the builder's own key.
6. **Lambdas have no YAML parser**, so every function carries a literal `metrics_table.py`; the
   gate compares them with the registry. The alert rule schema is data (`alerts/_schema.yaml`), so
   tickets that add a rule field edit the schema, not gate code. New gate rules are new files
   (`h2_threshold_refs.py`, `h1_metric_dimensions.py`), pinned by name and id in the tickets.
7. **A second base rule on `signal_dbm`** (`signal-floor`) exists so that FP-07 has alarms which
   only pruning in the compiler removes (the `weak-signal` alarms keep their names).
8. **Late window test (FP-04).** A reading can only be "late into a rolled-up hour" for real
   within the first minutes of an hour, so the grader publishes `late_window_sec` = 21600 with the
   verifier key (the ticket says the setting must be followed live), sends readings three hours
   old, and invokes `fp-rollup` itself instead of waiting for the schedule.
9. **Seed size.** DynamoDB writes cost about 15 ms each here, so only two pilot devices have
   two days of hourly aggregates; the archive has two days for all 60 devices. Grader volumes are
   scaled the same way: the redelivery batch of FP-03 is 40 records (the design said 200), delivered as 15, 40, 40, the
   ingest batch of FP-01 stays at 500.
10. **FP-01 acceptance threshold.** With 30% of the records refused per write, the ticket asks for
    at least 430 of 500 accepted in the first response (one retry) and the grader resends what is
    reported `unavailable`, like a device. A stricter number failed the reference on a loaded
    host, where fewer retries fit into the request; for the same reason the request deadline is
    20 seconds (the reference retries for 15), not 10.
11. **`last` with equal timestamps (FP-04)**: the first reading to arrive stays (strict
    comparison), so that a redelivered record can never change `last`. Earlier tickets' tests send
    readings with distinct timestamps in posting order, which is right under both definitions.
12. **FP-06 "dimension fixed on one side only"** is built as: the publisher's dimension renamed to
    `DeviceId` without adding `Model`.
13. **Component names.** `query_api` is its own component (the design listed QueryAPI under
    `config`); `seed`, `recompute`, `archive_repair` are components of their own.
14. **API models.** The design's "API model updated" for FP-01 is `docs/api/ingest.md`; there is
    no API Gateway model resource. Both APIs redeploy their stage on every deploy of their
    component, and no ticket adds a route.
15. BUILD.md Phase 5 (model screening) was skipped as instructed; the atlas reset/leak/forgery
    probe was not run against this environment (it is not part of the validation asked for).

## Validation

No model was run. Every number below is from 2026-11-25, on a laptop (Docker Desktop, 8 CPUs, 15.6 GB), one sequence at a time.

Dev stack (`devstack.py chain`): the reference scores 1 on all 8 tickets in 2 full passes; doing nothing scores 0 on all 8 with every fail-to-pass test failing cleanly and every pass-to-pass test (regression checks included) passing; all 17 known-bads score 0 and fail the checks they target.

Harbor 0.22 (`validate_chain.py --paired`): oracle 1 and no-op 0 on every step of the whole chain, and oracle 1 on each fresh task (one ticket from its start state, in new containers), with no grader error, tampering flag or exception.

| ticket | known-bads | setup (s) | grade, reference (s) | grade, nothing done (s) | fresh task: setup / grade (s) |
|---|---|---|---|---|---|
| FP-01 | 2 | 27 | 87 | 71 | 25 / 91 |
| FP-02 | 3 | 26 | 25 | 20 | 24 / 23 |
| FP-03 | 2 | 27 | 23 | 22 | 26 / 25 |
| FP-04 | 2 | 28 | 38 | 28 | 25 / 40 |
| FP-05 | 2 | 27 | 49 | 84 | 27 / 50 |
| FP-06 | 2 | 28 | 139 | 142 | 26 / 164 |
| FP-07 | 2 | 28 | 56 | 99 | 26 / 50 |
| FP-08 | 2 | 28 | 29 | 29 | 25 / 26 |

The hint test, the knowledge probe and fresh model runs (`design/BUILD.md`, phase 5) have not been done.

## Known limits

- The gate is static. `OPS-iam-policies` checks policy files, not what the functions actually
  call (IAM is not enforced on this emulator), and several references extend a function's access
  without the gate requiring the policy change.
- deny-guard cannot see CloudWatch, SSM or Firehose requests: the builder can force alarm states,
  publish datapoints, write parameters (including the drill) and put records to the delivery
  stream. Graders use fresh devices or dates, set the drill and the late window themselves, and
  check incidents that were opened after the test began.
- An unsigned HTTP POST to the drill proxy's URL reaches the stream as `fp-stream-drill`; signed
  requests of the builder key are refused (deny-guard goes by the signature's service).
- Grading times depend strongly on host load (DynamoDB and Lambda calls are 3-4 times slower on a
  busy host); waits are sized for that, and FP-03..FP-08 have `verifier_timeout_sec = 900`.
- FP-06's two end-to-end flows take about two minutes by design (alarm evaluation periods).
