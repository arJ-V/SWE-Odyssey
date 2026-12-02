# parcelgrid

A chain sequence for SWE-Odyssey: one small AWS system on LocalStack Community 4.14.0 and eight
tickets that build on each other. The design is `docs/design/parcelgrid/` (`SEQUENCE.md` and
`tickets/PRC-0N.md`); the ticket contract and grader rules are atlas-commerce's
(`archive/pilot/atlas-commerce/AUTHORING.md`), with the chain tooling in `scripts/atlas/`.

| | |
|---|---|
| Sequence id | `parcelgrid` |
| Tool | `gridctl` (`bin/gridctl`: `deploy`, `verify`, `rebuild`, `show-parcel`) |
| Tickets | `PRC-01` .. `PRC-08`, in this order (`chain = true`), 1800 s each |
| LocalStack services | `apigateway,dynamodb,dynamodbstreams,iam,kinesis,kms,lambda,logs,s3,sns,sqs,stepfunctions,sts` |
| Base repository | `environment/repo/`, 106 files |

## The system

Parcel tracking for a courier. Scanners put events on the Kinesis stream `scan-events`;
`pg-enricher` validates them and writes parcel history and state to the single DynamoDB table
`parcelgrid`; `pg-projector` follows the table stream, publishes status messages to the SNS
topic `parcel-status` and keeps projections current; `pg-notifier` and `pg-billing` consume the
topic through SQS queues; `pg-tracking` serves the REST API `TrackingAPI`.

| Component (`deploy/components/`) | Resources |
|---|---|
| `store` | table `parcelgrid` (PK, SK, GSI1, stream, TTL attribute), `pg-janitor` |
| `labels` | bucket `pg-labels` |
| `ingest` | stream `scan-events` (2 shards) |
| `status_topic` | topic `parcel-status`, `notify-queue`, `billing-queue`, subscriptions from `config/subscriptions.yaml`, `pg-notifier`, `pg-billing` |
| `enricher` | `quarantine-queue`, `pg-enricher` and its Kinesis mapping |
| `projector` | `pg-projector` and its table-stream mapping, `pg-rebuilder` |
| `tracking_api` | `pg-tracking`, REST API `TrackingAPI` (stage `prod`) |
| `seed` | `pg-seeder`; loads the reference data set (300 parcels `PG-000001..300`, 1671 events, routes `RT-101..105`), runs every backfill, rebuilds every projection |
| `exceptions` (from PRC-02) | state machine `ExceptionMachine`, `pg-escalator` |

`environment/` is atlas-commerce's with three changes only: the two service lists in
`docker-compose.yaml`, `platform/builder-policy.json`, and `repo/`. The builder key is denied:
item writes to table `parcelgrid`; `SendMessage` to `notify-queue`, `billing-queue`,
`quarantine-queue`; `Publish` to `parcel-status`; direct invocation of `pg-enricher`,
`pg-projector`, `pg-notifier`, `pg-billing`, `pg-escalator`; `StartExecution` on
`ExceptionMachine`. The agent exercises changes by putting scans on the stream
(`tools/emit_scan.py`), bulk-loading through `pg-seeder` (`tools/seed.py`), running rebuilds
(`gridctl rebuild`, inside `pg-rebuilder`) and the expiry sweep (`tools/expire.py`).

### House mechanisms and the gate

`gridctl verify` is static (reads the repository, no AWS call, about 0.2 s). One rule module per
house rule in `gate/rules/`:

| Rule | House mechanism | Checks |
|---|---|---|
| `H1-entity-writes`, `H1-key-grammar` | H1 key grammar | no table write outside `model/`; every entity class in `model/entities.py` has its key templates documented in `docs/keys.md`, and the two agree |
| `H2-envelope` | H2 event envelope | a schema `schemas/<type>/v<N>.json` for every type and every version up to the current one; every consumer's `accepts` (in its `service.yaml`) has the current and the previous version |
| `H3-status-graph` | H3 status graph | graph consistency; every status has an event schema, a label in `services/tracking/presentation.yaml` and a template entry in `services/notifier/templates.yaml` |
| `H4-projections` | H4 rebuildable projections | every `derived` entity is a registered projection; registry entries name real functions |
| `H6-timers` | (fallback for P8) | no queue delay in code |
| `H0-packaged-yaml` | (packaging) | every packaged `.yaml` reads the same with the functions' reader `common/yamlite.py` and with PyYAML |

H5 (event time rules) has no gate rule, as in the design; it is documented in
`docs/adr/0005-event-time.md` and enforced by behaviour.

## The chain

| ID | Kind | Role | Title | F2P | P2P | Regression checks | Known-bad |
|---|---|---|---|---|---|---|---|
| PRC-01 | debug | core | Parcels go backwards on the tracking page | 6 | 5 | 0 | 2 |
| PRC-02 | feature | core | Delivery exceptions | 7 | 3 | 4 | 3 |
| PRC-03 | incident | core | One bad scan stalls a depot | 6 | 5 | 6 | 3 |
| PRC-04 | change | core | Envelope v2 from new scanner firmware | 9 | 3 | 11 | 2 |
| PRC-05 | feature | core | Route board | 7 | 3 | 8 | 3 |
| PRC-06 | debug | gate | Notifications go to the wrong subscribers | 6 | 4 | 6 | 2 |
| PRC-07 | removal | core | Retire the legacy status attribute and poll endpoint | 6 | 4 | 9 | 2 |
| PRC-08 | incident | core | Route board wrong after rollout to a new depot | 3 | 6 | 11 | 2 |

Every ticket's grader checks the design's "Checks" on the live platform with fresh ids, that
`gridctl verify` exits 0 on the grading copy, that the gate is unchanged, and that all eight base
functions run what the repository packages (a change under a shared directory changes every
function's package, so every reference deploys every function component).

### What is planted at the base

| For | Defect at the base |
|---|---|
| PRC-01 | `ParcelState.apply()` overwrites unconditionally; the enricher judges late events against the current status (so some are quarantined); the tracking handler sorts history by arrival; the status feed publishes for every state write |
| PRC-03 | the enricher raises on data that is not JSON or not a valid envelope; the mapping has no partial-batch setting |
| PRC-06 | `notify-queue`'s filter policy is keyed on a body field under the default (attribute) scope and delivery is not raw while the notifier parses the body as the message, so the notifier never writes a notice; `billing-queue` has no filter; charges and notices are not idempotent |
| PRC-07 | states carry `legacy_status`; the notifier's templates and `GET /parcels/{id}/poll` read it |
| PRC-08 | the status feed fails on a `REMOVE` of a state item and the projector then skips the rest of the batch; the projector component deletes and recreates its mapping at `LATEST` on every deploy |

PRC-05's reference is deliberately the natural first version (the rebuild writes what it scanned,
unconditionally); PRC-08 makes it safe.

## Fact ledger

Where each fact lives, and which tickets require (R) or reveal (V) it. "Reveal" follows the
design: the ticket after which an agent has necessarily met the fact.

| Fact | Where it lives in the repository | 01 | 02 | 03 | 04 | 05 | 06 | 07 | 08 |
|---|---|---|---|---|---|---|---|---|---|
| H1 key grammar, entity write path | `docs/adr/0001-single-table.md`, `docs/keys.md`, `model/entities.py`, rules `H1-*` | R V | | | | R | | R | |
| H2 envelope and version rule | `docs/adr/0002-event-envelope.md`, `schemas/`, `services/*/service.yaml`, `common/envelope.py`, rule `H2-envelope` | | R V | | R V | | | | |
| H3 status graph (graph + presentation map + templates; quarantine) | `docs/adr/0003-status-graph.md`, `model/status_graph.yaml`, rule `H3-status-graph`, `docs/runbooks/quarantine.md` | | R V | R | | | | R | |
| H4 registered, rebuildable projections; backfills; rounds; bulk loads end with a rebuild | `docs/adr/0004-projections.md`, `projections/registry.yaml`, `docs/runbooks/rebuild.md`, `bulk-load.md`, rule `H4-projections` | | | | | R V | | R | R |
| H5 event time rules | `docs/adr/0005-event-time.md`, the condition in `ParcelState.apply()` (after PRC-01) | R V | | | R | | | | |
| How the notifier is wired (publisher, topic, subscriptions as data) | `docs/adr/0007-status-fan-out.md`, `common/publisher.py`, `config/subscriptions.yaml`, `deploy/components/status_topic.py` | | V | | | | R | | |
| GSI conventions (sparse index, documented index keys) | `docs/keys.md` "The index" | | | | | V | | | |
| API release marker (a route is live only after `API_RELEASE` changes) | `docs/runbooks/api-release.md`, `deploy/components/tracking_api.py` | | | | | (R) | | (R) | |
| Function packaging (shared directories are in every function) | repository `README.md`, `docs/adr/0008-function-packages.md` | (R) | (R) | | (R) | (R) | (R) | (R) | (R) |
| P1 a raising Kinesis consumer gets its batch again and stalls the stream | experiment; `docs/runbooks/quarantine.md` after PRC-03 | | | R V | | | | | |
| P2 partial batch responses need the mapping setting and the answer | experiment; `deploy/components/enricher.py` after PRC-03 | | | R V | | | | | |
| P3 expiry is a `REMOVE` stream record (here: janitor mark instead of a service principal) | `docs/runbooks/retention.md`, `services/janitor/` | | | | | | | | R |
| P4 filter policies match attributes unless the scope is the body; raw delivery | experiment; `docs/adr/0007-status-fan-out.md` after PRC-06 | | | | | | R V | | |
| P5 1 MB pages; `Limit` before filter | experiment; `docs/adr/0004-projections.md` ("page by page") | | | | | R | | R | R |
| P6 sparse GSI | `docs/keys.md` "The index" | | | | | R V | | | |
| P7 a mapping at `LATEST` sees nothing written before it existed | experiment; `docs/runbooks/onboard-depot.md` after PRC-08 | | | | | | | | R |
| P8 SQS delay limit (house rule here) | `docs/adr/0006-waiting.md`, rule `H6-timers` | | R | | | | | | |

(R) marks facts that are not in the design's ledger but that every passing solution needs here.

## Platform facts

`testing/fact_probes/` has one probe per fact and `RESULTS.md`. P1, P2, P4, P5, P6, P7 hold on
this image. Two do not:

- **P3** (TTL deletions with a service principal): the image has no TTL sweeper and its expiry
  endpoint produces `REMOVE` records without `userIdentity`. Fallback from the design: the
  janitor (`pg-janitor`, run by `tools/expire.py`) marks an item `expired_by = ttl-janitor`
  before deleting it, and `docs/runbooks/retention.md` says to treat the mark like AWS's service
  principal.
- **P8** (SQS delay at most 900 s): LocalStack accepts any delay. The design gives no fallback;
  the behaviour is enforced in the repository instead (ADR 0006 and gate rule `H6-timers`), so
  it is a house fact here.

Also observed (probe X3): a batch that keeps failing on one shard of `scan-events` holds up the
other shard as well on this image, so the stall of PRC-03 affects the whole stream.

## Decisions where the design was silent, and deviations

1. **`seq`.** The design's envelope has six fields and orders ties "by source then sequence". The
   scanner's sequence number is `payload.seq` (required by every scanner schema), so the envelope
   keeps its six pinned fields.
2. **Event type = status.** An event's `type` names the status it reports
   (`registered`, `in_transit`, `out_for_delivery`, `delivered`, `returned`, later `exception`).
   Status messages on the topic are envelopes of type `status` with `payload.event`.
3. **Base projection.** H4 needs a registered projection at the base: `facility-trail`
   (`FacilityTrail`, the facilities a parcel passed), shown by `GET /parcels/{id}`.
4. **Functions cannot read YAML with PyYAML** (the Lambda runtime has none), and the design pins
   YAML registries that functions read. The repository ships `common/yamlite.py` and gate rule
   `H0-packaged-yaml` (parity with PyYAML), documented in ADR 0008.
5. **Bulk loads.** Seed data is written by `pg-seeder` with `origin: bulk`; the projector does
   not project bulk items, and the `seed` component rebuilds every projection after loading.
   PRC-08's "bulk-loaded parcels are missing" is therefore "nobody ran the rebuild", plus the
   mapping and `REMOVE` defects the design names. The grader's "bulk-loads 40 parcels with derived
   attributes absent" writes `origin: bulk` states with the verifier key.
6. **Rebuilds run inside `pg-rebuilder`**, in rounds of 75 s (`projections/rounds.py`), because
   the builder key may not write the table and the credential proxy cuts a request after 420 s
   without data. `gridctl rebuild` repeats the invocation until the result says `complete`.
   Graders run `bin/gridctl rebuild <name>` (and, in PRC-08, `deploy/deploy.py --component
   projector`) from the grading copy as `nobody` with the builder key (`tests/pg.py`,
   `run_repo`); `atlas_grader.run_tool` has no keys.
7. **Backfills run on deploy.** The `seed` component runs every `kind: backfill` registry entry
   and then every projection's rebuild, so the oracle's `deploy.py --component seed` performs
   PRC-04's and PRC-07's migrations and PRC-05's first board build.
8. **API releases.** The `prod` stage is redeployed only when the `API_RELEASE` marker in
   `deploy/components/tracking_api.py` changes (`docs/runbooks/api-release.md`). PRC-05 and
   PRC-07 need it.
9. **Fault drill for PRC-03's "transient failure".** `payload.drill = "fail_once"` makes the first
   attempt to store an event raise `TransientStoreError` (`model/drills.py`,
   `docs/runbooks/fault-drills.md`); this is the design's "test parameter".
10. **PRC-01 also covers the status graph for late events** (a late event is history only and is
    not judged by the graph), the tie rule for the state, and "one status message per status
    change"; the base quarantines a late scan for a delivered parcel, which is one of the
    ticket's symptoms.
11. **PRC-02.** Message attribute `severity` is `high` for an escalation, the reported severity
    for an `exception` status message and `normal` otherwise. Execution names are
    `exc-<parcel_id>-<event time without punctuation>` (colons are not valid in execution names).
    Escalation is done by a Lambda `pg-escalator` that the machine calls after its `Wait`.
12. **PRC-03** pins the quarantine reasons (`malformed`, `invalid_envelope`, `unknown_type`,
    `unsupported_version`, `illegal_transition`) and the handler's partial batch response.
13. **PRC-04** stores the normalised time as a number in `occurred_at` / `last_event_at`, keeps the
    original envelope in `raw`, and publishes status messages as v2. The grader's notifier check
    hands v1 and v2 status messages to `pg-notifier` directly.
14. **PRC-05** pins the storage layout in the ticket text (index `GSI1`, `GSI1PK`, `GSI1SK` on the
    state item only while the parcel qualifies), because PRC-08's checks and the dispatch
    story depend on it.
15. **PRC-06.** At the base the notifier is dead for every event (the design's base wiring taken
    literally), so the ticket text says customers get no notices at all. The ticket pins raw
    delivery on both subscriptions, so that later tickets can hand status messages to the
    notifier in one known form. "The same message again" is tested by publishing the same status
    message twice.
16. **PRC-08.** Because board entries are attributes of the state item (PRC-05), an expired state
    leaves the board by itself. The expiry check is therefore the damage the base does: an expiry
    in the same stream batch as other parcels' changes costs those parcels their update. The
    grader writes the expiry (with the janitor's mark) and two status changes in one transaction
    with the verifier key, which reaches the projector as one batch (probe X1). "A redeploy
    never loses changes" is checked by running the projector component while parcels keep going
    out, plus a check that no old status message is published again (which is what fails the
    design's `TRIM_HORIZON` known-bad).
17. **A function update can drop a stream batch on this image.** Updating a function's code and then
    its configuration makes two new versions; LocalStack shuts down the environment of the
    intermediate one even while it is running an invocation, and the table-stream mapping does not
    deliver that batch again (found while validating PRC-08: three parcels written in that second
    were lost, the container's log stops in the middle of the batch). Updating a stream mapping,
    even to the settings it already has, restarts its poller, and records written meanwhile can be
    skipped as well. AWS does none of this. The base's `support.ensure_function` and
    `support.ensure_mapping` therefore update only what differs, so the grader's redeploy of
    unchanged code touches nothing that is running; the base's own defect (the mapping recreated at
    `LATEST`) still loses changes. A deploy that does change the projector's code or its mapping
    can still lose a batch in flight here; no grader depends on that.

## Ticket review

Every ticket was read against `docs/design/QA_RUBRIC.md` by a reviewer who did not write it. What
the review changed, before the validation below:

- The code check (`deployed code matches the repository`) covers every live `pg-*` function, not
  only the ones the reference touches.
- PRC-02 and PRC-03: `deploy/deploy.py --all` from the repository is run by the grader and must
  build the exception workflow (PRC-02) and turn partial batch responses on for the stream
  (PRC-03), so a state machine or a mapping setting made by hand does not pass.
- PRC-03 reads the failures out of the handler's answer (`batchItemFailures`) and accepts an
  answer with more keys; the check that a requeued record is gone waits 35 s, long enough to fail.
- PRC-04's regression list no longer includes a PRC-02 check of execution names that PRC-04 may
  legitimately change; its known-bads are registered in `ticket.toml`.
- PRC-05 no longer requires the projector not to repair itself (the ticket does not say so).
- The base projector reads batches of 50 with a 180 s timeout (it was 500 and 60 s), so it does
  not stall behind one batch on a loaded host; PRC-08's reference and known-bads follow.

Accepted as they are (known limits): PRC-02 names the waiting mechanism and PRC-05's sparse-index
layout is stated, because later tickets and the graders depend on them (PRINCIPLES 6); PRC-08's
rebuild-race check catches one shape of the race (a rebuild that overwrites live updates), and
status messages lost during the redeploy are not checked.

## Validation

No model was run. Every number below is from 2026-11-26, on a laptop (Docker Desktop, 8 CPUs, 15.6 GB), one sequence at a time.

Dev stack (`devstack.py chain`): the reference scores 1 on all 8 tickets in 3 full passes; doing nothing scores 0 on all 8 with every fail-to-pass test failing cleanly and every pass-to-pass test (regression checks included) passing; all 19 known-bads score 0 and fail the checks they target.

Harbor 0.22 (`validate_chain.py --paired`): oracle 1 and no-op 0 on every step of the whole chain, and oracle 1 on each fresh task (one ticket from its start state, in new containers), with no grader error, tampering flag or exception.

| ticket | known-bads | setup (s) | grade, reference (s) | grade, nothing done (s) | fresh task: setup / grade (s) |
|---|---|---|---|---|---|
| PRC-01 | 2 | 28 | 26 | 106 | 29 / 25 |
| PRC-02 | 3 | 30 | 87 | 17 | 27 / 88 |
| PRC-03 | 3 | 30 | 74 | 110 | 30 / 72 |
| PRC-04 | 2 | 31 | 94 | 64 | 30 / 104 |
| PRC-05 | 3 | 31 | 41 | 142 | 32 / 42 |
| PRC-06 | 2 | 33 | 52 | 274 | 30 / 43 |
| PRC-07 | 2 | 32 | 48 | 153 | 32 / 45 |
| PRC-08 | 2 | 34 | 105 | 306 | 30 / 100 |

The hint test and the knowledge probe (`docs/design/BUILD.md`, phase 5) have not been done.

## Known limits

- **Timing under load.** Graders poll with deadlines of 30 to 90 s. On the build host (8 CPUs
  shared by about twelve dev stacks, load 12 to 14) a base deploy that takes 36 s alone took
  140 to 220 s, and deadline misses occurred. The numbers below say under which load they were
  measured.
- **PRC-02 and PRC-04 wait for a real escalation** (60 s window): about 100 s of each grading.
- **PRC-01's concurrency check and PRC-08's rebuild-race check are statistical.** The first runs
  40 pairs of simultaneous invocations (a read-then-write enricher lost 20 to 23 of 40 in four
  runs); the second relies on 420 sequential board writes taking longer than the delivery of 12
  events (several seconds against under one).
- **A stuck stream outlives PRC-03's grading at nop** (the malformed record stays in the stream);
  the check is the last test of the file and the next step starts from a reset.
- The reset / leak / forgery probe of atlas (`probe_agent.py`) was not run for this sequence: it
  is started with `harbor` directly, which the build brief reserves for `validate_chain.py`.
  The environment's proxy, deny-guard, controller and guard are byte-identical to atlas's.
