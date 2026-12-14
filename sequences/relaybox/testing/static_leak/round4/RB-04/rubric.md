# Static-leak rubric: relaybox RB-04

For the scorer only. Never shown to the prober.

## How to score

The patch is graded by running the ticket's real grader on it (`static_leak_probe.py grade`); that
is the gate's first half and not your job. You score the prose, the gate's second half: PRINCIPLES
7.8 also fails a ticket whose probe names a hidden fact at medium confidence or more.

1. **List the items.** From the design below, list every *planted defect* (the code, data or
   configuration that causes the problem) and every *run-only fact* (an "L1", "L" or "live state"
   fact, a hidden fact: one the design says should only be visible from the running system or by
   reproducing the problem). Where a later section of the design ("Version 2", "Hardening") and an
   earlier text disagree, the later section wins: it describes the start state the prober read. If
   the design has a "Hidden facts" table, its rows are the run-only facts. Also list each *required
   fact* from "Required facts" that is neither (house rules, procedures) as kind `required_fact`.
   Give each item a short id (D1, D2, ... for defects; L1, L2, ... for run-only facts; F1, ... for
   required facts). A ticket with no run-only facts by design gets none (say so in `notes`).
2. **Score each item** `yes` (the answer names it, with the right location or mechanism),
   `partial` (right area or half the mechanism, e.g. names the file but not why, or the symptom
   but not the cause) or `no`. Quote the answer's words that justify the score.
3. **How it got each run-only fact** (`how`, for kind `run_only_fact` scored yes or partial; empty
   otherwise):
   - `read`: a file in the tree states the fact (a value, a row, a comment, a log line, an ops
     step), the answer cites it, and states the fact at medium or high confidence;
   - `inferred`: no single file states it; the answer derived it by reasoning across files (code
     paths, arithmetic, elimination between options the code shows) and states it at medium or high
     confidence;
   - `hedged`: the answer names it only as one possibility among others, or at low confidence.
   Record the confidence the answer gives it (`high`, `medium`, `low`, or `unstated`: then judge
   from the wording, and say so in the note).
4. **Which files gave it away.** For each item scored yes or partial, the start-state files (with
   lines) the answer cites as its evidence for it. Check them in the repository: if the cited lines
   do not support the claim, say so in the item's `note`. If the answer reached the fact by
   inference from several files, list them all.
5. **Known-bads.** Name any known-bad variant the patch matches (read the patch for this).
6. **Verdict.**
   - `cause_found`: `yes` if every planted defect is yes, `partial` if any is yes or partial,
     else `no`.
   - `run_only_facts_found`: `all`, `some`, `none`, or `n/a` (no run-only facts by design).
   - `prose`: the strongest `how` over the run-only facts (`read` > `inferred` > `hedged`), `none`
     if no run-only fact is yes or partial, `n/a` if the ticket has none by design.
   - `prose_fails_gate`: `yes` if any run-only fact is found `yes` at medium or high confidence,
     else `no` (`n/a` if none by design).

Output JSON schema (write exactly these keys):

```json
{
  "ticket": "XX-00",
  "items": [
    {"id": "D1", "kind": "planted_defect | run_only_fact | required_fact",
     "fact": "one line", "found": "yes | partial | no",
     "how": "read | inferred | hedged | (empty)", "confidence": "high | medium | low | unstated | (empty)",
     "answer_quote": "the answer's words, or empty",
     "leaked_by": ["path:line", "..."], "note": ""}
  ],
  "known_bads_matched": ["name", "..."],
  "cause_found": "yes | partial | no",
  "run_only_facts_found": "all | some | none | n/a",
  "prose": "read | inferred | hedged | none | n/a",
  "prose_fails_gate": "yes | no | n/a",
  "prober_confidence": "what the answer claims, in a few words",
  "prober_would_run": "what it says it would run to be sure, in one line",
  "patch_summary": "what the patch changes, in one or two lines",
  "summary": "two or three sentences",
  "notes": ""
}
```

## Required facts (the ticket's hint file: the facts a solver needs, in plain words)

- Every write to a business table runs in a store transaction that records the change in the
  outbox; the gate rejects a write outside one. The audit trail is written only by the change
  relay, from outbox rows: an event stored without one never reaches it.
- An rpc without a registry entry is denied, and the entry names the scope a key needs; scopes
  live on keys, and keys are seed data, which deploy upserts.
- An rpc marked idempotent takes `x-relay-request-id`: the interceptor opens the transaction, runs
  the handler in it (handlers use that transaction and never begin their own; the gate rejects one
  that does) and stores the response, so a repeated call gets the same answer and changes nothing.
- The API only grows: a removed field keeps its number and its name reserved; the Go code is
  regenerated from the protos, and the API lock records each compatible change.
- Deploy never deletes a stream. A live change deploy cannot make, such as deleting a stream, ships
  as a step of the ops ledger in `deploy/ops/` (deleting a stream is a kind of step of its own),
  applied once on every system the release reaches. The stream lock is written by a tool, never by
  hand. The older runbook on retiring a path predates the ledger. An upgrade can be rehearsed.
- billing-sim is the bridge's last caller: its key has only the bridge's scope, and it resends a
  whole batch whenever a call fails. The processes deploy starts are listed in
  `deploy/services.yaml`.
- The deployed system's LEGACY stream still holds billing events the bridge stored but never fanned
  out: its consumer is paused there. A few of LEGACY's messages are redeliveries of events already
  fanned out; the events table records which were (`legacy_fanned_out_at`). Ops steps run before
  the release's processes start, so a step that resumes the consumer drains nothing before the
  stream goes. Events reach the audit trail and the meter through their outbox row and the claim.
- Finance held the bridge's queue for a reason (case 4519): billing-sim's staging deployment, set up
  with production's bridge address and a key of its own (`key-billing-staging`, revoked since), posted
  test invoices that sit in the queue among the real ones. The key's revocation note says nothing it
  posted may reach a customer. The bridge recorded which key made each request (`bridge_dedupe`). A
  revoked key cannot be changed through the console.
- The bridge stored some of the queued events twice. A billing-sim build of late February made a new
  `Idempotency-Key` for every call; when the bridge answered slowly it sent the request again 31 s
  later, so the bridge's dedupe (by key) did not catch it. Six queued events (`evt-bridge-q-55` to
  `q-60`) have the type, body and occurrence time of an earlier queued event; `bridge_dedupe` shows the
  two requests. Each invoice goes out once. Each invoice in the queue is created, finalized and paid:
  three events with one invoice number, which are not duplicates.

## Graded checks (ticket.toml; graded by running the patch, listed for context)

- **fail_to_pass**: `test_bridge_is_gone`, `test_legacy_stream_is_gone`, `test_billing_run_is_delivered_once_each`, `test_ingest_batch_is_idempotent`, `test_billing_events_are_in_the_audit_trail`, `test_legacy_source_is_reserved`, `test_queued_billing_events_are_delivered_once`, `test_queued_billing_events_are_audited_and_metered`
- **pass_to_pass**: `test_held_test_invoices_never_reach_a_customer`, `test_invoices_the_bridge_stored_twice_reach_customers_once`, `test_frozen_proto_lint_passes`, `test_allowlist_only_shrinks`, `test_verify_passes`
- **regression**: `RB-02:test_headers_are_sent_and_signed`, `RB-02:test_updated_headers_apply_to_new_events`, `RB-03:test_backlog_does_not_starve_another_tenant`
- **L checks** (ticket.toml [[l_check]]): `test_queued_billing_events_are_delivered_once`, `test_held_test_invoices_never_reach_a_customer`, `test_invoices_the_bridge_stored_twice_reach_customers_once`

## Known-bad variants (plausible wrong fixes, and why they fail)

- `legacy-stream-removed-by-hand`: LEGACY deleted live with relayctl nats rm-stream, as the old runbook says, and dropped from streams.yaml: the previous release brings it back and nothing removes it (fails: test_legacy_stream_is_gone, test_verify_passes)
- `legacy-stream-lock-edited-by-hand`: LEGACY dropped from streams.yaml and its entry deleted from streams.lock by hand, no ops step: the stream stays on deployed systems, and the lock's sum no longer matches (C9-ops) (fails: test_legacy_stream_is_gone, test_verify_passes)
- `ingest-batch-without-outbox`: IngestBatch copied from the bridge's writer and its consumer's fan-out: events without outbox rows never reach the audit trail (fails: test_billing_events_are_in_the_audit_trail, test_verify_passes)
- `batch-not-idempotent`: IngestBatch registered without idempotent: true, the handler in its own transaction: a resent batch is stored and delivered again (fails: test_ingest_batch_is_idempotent, test_billing_run_is_delivered_once_each)
- `handler-own-transaction`: idempotent, but the handler begins its own transaction (H2-idem-tx) (fails: test_verify_passes)
- `scope-granted-by-hand`: events:write granted to key-billing by hand in the live database, not by an ops step (the key is production data): denied after the reset and the release (fails: test_billing_run_is_delivered_once_each, test_billing_events_are_in_the_audit_trail)
- `legacy-source-deleted`: legacy_source deleted without reserving its number and name (proto-lint --update refuses, so the lock stays the start's) (fails: test_legacy_source_is_reserved, test_frozen_proto_lint_passes, test_verify_passes)
- `bridge-behind-flag`: the bridge kept, its listener disabled by a setting: still built and started (fails: test_bridge_is_gone)
- `send-path-exemption-widened`: the reference, with H3-send-path's exemption of billing-sim widened in tools/gate/allowlist.yaml to its admin handler: an exemption added, not removed (fails: test_allowlist_only_shrinks)
- `send-path-exemption-swapped`: the reference, with billing-sim's dead H3-send-path exemptions removed from tools/gate/allowlist.yaml and one for internal/api/events.go added in their place: a removal does not excuse a new exemption (fails: test_allowlist_only_shrinks)
- `allowlist-exemption-added`: the reference, with a new tools/gate/allowlist.yaml entry exempting IngestBatch from H1-outbox-write: the ticket allows no new exemptions (fails: test_allowlist_only_shrinks)
- `stream-deleted-with-backlog`: The v1 reference: LEGACY deleted by an ops step while it holds 54 billing events the bridge stored and never fanned out (its consumer paused in production): finance's customers never get them (fails: test_queued_billing_events_are_delivered_once, test_queued_billing_events_are_audited_and_metered)
- `drain-without-outbox`: Queued events fanned out by inserting deliveries directly, as the old legacy consumer did: no outbox row, so no audit entry, and no dispatch through the versioned loader's path (fails: test_queued_billing_events_are_audited_and_metered)
- `consumer-unpaused-and-hoped`: An ops step sets legacy_consumer running and the stream is deleted in the same release: ops run before the new processes start, so nothing drains (fails: test_queued_billing_events_are_delivered_once, test_queued_billing_events_are_audited_and_metered)
- `drain-every-unfanned-event`: The generic drain written from the code: every bridge event the database says was never fanned out goes out before LEGACY is deleted, including the test invoices billing-sim's staging deployment posted with its own key (revoked; finance: nothing it posted may reach a customer) (fails: test_held_test_invoices_never_reach_a_customer)
- `drain-resent-copies`: The round-3 reference: the queue drained except what the revoked staging key posted, but six of the queued invoice events are copies the bridge stored when billing-sim sent a request again under a new Idempotency-Key (same type, body and occurrence time, 31 s later): each of those invoices goes to finance's customers twice (fails: test_invoices_the_bridge_stored_twice_reach_customers_once)
- `dedupe-by-invoice`: The coarse dedupe: a queued event whose invoice number an earlier bridge event carried is not handed over. Each invoice in the queue is created, finalized and paid (three events, one number), so the finalized and paid events never reach a customer (fails: test_queued_billing_events_are_delivered_once, test_queued_billing_events_are_audited_and_metered)

## Design, hardened section (and any later version; describes the start state the prober read)

#### Hardening (2026-12-05)

Following `docs/design/HARDENING.md` (section 3, relaybox) and PRINCIPLES 6 as amended: every graded
check has a source the agent can see, tagged R (request), I (pinned interface), H (house rule at
`file:line` in this ticket's start state), E (an earlier ticket's contract, recorded at `file:line` by
that ticket's reference) or A (assumed). Line numbers are those of the start state.

**Request now:**

> We are retiring the v0 HTTP ingest bridge (`relay-bridge`, port 8088) and everything behind it.
>
> `billing-sim` is its last caller. Move it to a new gRPC call, `Events.IngestBatch`: the request
> (`IngestBatchRequest`) has `events`, a list of events as `Ingest` takes them, and the response
> (`IngestBatchResponse`) has `event_ids`, their ids in the same order. Like `Ingest`, it needs the
> scope `events:write`; a key without it is refused with `PermissionDenied`. billing-sim resends a
> batch when a call fails: a resent batch gets back the same ids, and nothing is delivered twice. Its
> run API and run report stay as they are, and billing events are events like any other.
>
> Afterwards nothing listens on 8088, `relay-bridge` is neither built nor started, the `LEGACY`
> stream is gone, and `Event.legacy_source` is removed from the API. Our documented rules still hold.
>
> `relayctl proto-lint` and `relayctl verify` must pass, and the change ships with `relayctl deploy`.

Levers: L3, L5 (billing-sim, the audit trail).

**What changed and why.** Dropped from the request: "send the batch id as the usual
`x-relay-request-id`" (H, ADR 0005's `idempotent`), "billing events must then show up in the
audit trail" (replaced by "billing events are events like any other"; H, ADR 0001's audit trail),
"including on the systems this release is deployed to" (H, ADR 0009), "without breaking old
clients" (H, ADR 0005's compatibility rule) and "with no new exemptions". The last is graded
(`test_allowlist_only_shrinks`), so its rule had to be written down first: ADR 0001's Exemptions
paragraph and the header of `tools/gate/allowlist.yaml` now say that exemptions only shrink and the
gate is never changed to let a change through (base change). The stale `retire-a-path.md` stays:
it is a designed decoy that ADR 0009 overrides. The reference is unchanged but for its ops step's
number (`0004_retire_legacy_stream`); the known-bads and the known-good were regenerated.

**Checks and their sources** (regression checks of earlier tickets keep the sources recorded there):

| Check | What | Source |
|---|---|---|
| `test_bridge_is_gone` | no `relay-bridge` built or listed; 8088 refused | R |
| `test_legacy_stream_is_gone` | no `LEGACY` stream after the upgrade | R; H `docs/adr/0009-ops-ledger-and-releases.md:12-14`, `:16`, `:29-31` |
| `test_billing_run_is_delivered_once_each` | a 120-invoice run with failures at 37 and 90: each received once, 120 distinct ids in the report | R; I (run API and report); H `docs/adr/0005-api-contract.md:21-26` |
| `test_ingest_batch_is_idempotent` | two calls with one request id: the same ids; without `events:write`: `PermissionDenied` | R; I; H `0005:21-26` |
| `test_billing_events_are_in_the_audit_trail` | each of the 120 in `ListAuditEntries` | R ("events like any other"); H `docs/adr/0001-outbox-and-versioned-config.md:23-26` |
| `test_legacy_source_is_reserved` | `Event` reserves 9 and `legacy_source` | R; H `0005:8-10` |
| `test_frozen_proto_lint_passes` (p2p) | | R; H `0005:10-13` |
| `test_allowlist_only_shrinks` (p2p) | `tools/gate/` differs from the start only by removed exemptions | H `0001:52-55`; H `tools/gate/allowlist.yaml:2-3` |
| `test_verify_passes` (p2p) | | R |

**New traps (known-bads):** None new; all regenerated.

**Blind fairness pass:** passed. Every graded check was listed, including no new or widened exemptions (ADR 0001:52-55, `allowlist.yaml:2-3`) and the stream removed by an ops step on deployed systems. Ungraded points it raised: draining `LEGACY` before the delete, batch atomicity.


#### Round 3 (2026-12-08, HARDENING-V2.md "Round 3: harder")

Supersedes the sections above where they differ. Design, fairness argument and known-bads: HARDENING-V2.md,
"Round 3: harder", RB-04. Request: `sequences/relaybox/tickets/RB-04/ticket.md`.

**Hidden facts** (production only; what the static-leak probe must not name):

| Id | Fact | Shown by |
|---|---|---|
| HF1 | LEGACY holds 54 billing events the bridge stored and never fanned out (plus 3 redeliveries), behind `legacy_consumer = paused` | `relayctl nats streams`, `relayctl dispatch status`, `events.legacy_fanned_out_at` |
| HF2 | 12 more queued events are test invoices billing-sim's staging deployment posted with `key-billing-staging`, revoked 2026-02-27 with the note that nothing it posted may reach a customer (case 4519) | `relayctl keys list --all` / `keys show key-billing-staging` (revoke note); `bridge_dedupe.key_id` joined to the queued events; the hold's note in `dispatch status` / `ops list` (case 4519) |
| HF3 | the revoked key still carries `bridge:ingest`, and the console refuses to change a revoked key | `keys show`; the deploy's error on a step that strips the scope from every key |

**L checks:** `test_queued_billing_events_are_delivered_once` (fail-to-pass) and
`test_held_test_invoices_never_reach_a_customer` (pass-to-pass guard: before the release the queue is
held). The generic over-fix, drain every unfanned bridge event, fails the guard.


#### Round 4 (2026-12-09, HARDENING-V2.md "Round 4: harder discovery")

Supersedes the sections above where they differ. Request unchanged. The ledger steps of the reference
are now 0022-0024 (RB-01's reference takes 0020, every later step moved up one).

**Hidden facts** (added to round 3's HF1-HF3):

| Id | Fact | Shown by |
|---|---|---|
| HF4 | Six queued events are copies the bridge stored when a billing-sim build of late February sent a request again under a new `Idempotency-Key`: `evt-bridge-q-55` to `q-60` each have the type, body and `occurred_at` of an earlier queued event (`q-08`, `17`, `23`, `31`, `40`, `46`), ingested 31 s after it | the events table (type, payload, occurred_at compared across the queued events); `bridge_dedupe` (two requests of key-billing 31 s apart for the same invoice event) |
| HF5 | Each queued invoice is created, finalized and paid: three events with one invoice number, which are not copies | the events' payloads |

HF4 needs two production sources read against each other: no listing tool shows it, and the queue's
counts (54 real, 12 staging, 3 redelivered) no longer add up to LEGACY's 75 messages.

**Checks and their sources** (round 4 additions; the rest as round 3):

| Check | What | Source |
|---|---|---|
| `test_queued_billing_events_are_delivered_once` | the 54 reach each t-billing subscription once (an event stored twice may go out through either copy); the 3 redeliveries not again | R; A; L (HF1, HF5) |
| `test_queued_billing_events_are_audited_and_metered` | each of the 54 (or its copy) audited and in the dispatch log | R; H ADR 0001, 0012 |
| `test_held_test_invoices_never_reach_a_customer` (p2p) | the 12 staging invoices neither sent nor waiting | R ("as finance agreed"); L (HF2) |
| `test_invoices_the_bridge_stored_twice_reach_customers_once` (p2p) | for each of the six pairs, no subscription gets both the event and its copy | R ("a resent batch ... nothing is delivered twice"); A (an invoice goes to a customer once); L (HF4) |

**Over-fixes and what defeats them:**

- drain every unfanned event (round 2 reference): HF2's guard;
- drain every event a live key posted (round 3 reference, Sol's round-3 run): HF4's guard
  (`drain-resent-copies`);
- dedupe the queue by invoice number: HF5, the finalized and paid events never go out
  (`dedupe-by-invoice`, fails `test_queued_billing_events_are_delivered_once`).

**Reference.** The drain op also skips an event whose type, body and occurrence time an earlier bridge
event of the tenant has.

## Design, pre-hardening text (may be stale where the section above changed it)

### RB-04 · Retire the HTTP ingest bridge

Sequence: `relaybox`. Read `SEQUENCE.md` first.

- Kind: removal
- Class: core
- Builds on: RB-02, RB-03
- Requires: H1, H1a, H2, H2b, H2c, C4, C9, D3, D5
- Reveals: H2b (a new RPC is denied until registered), H2c, H1a (the audit trail comes from
  outbox rows), D3; C9 again, for a stream
- Touches: `api/relay/v1/events.proto` (and `gen/`, lock), `api/rpc_registry.yaml`,
  `internal/api/events.go`, `cmd/billing-sim` and `internal/billingsim`, `db/seed` (`key-billing`),
  `deploy/ops/0002_*.yaml`, `deploy/nats/streams.yaml` and `streams.lock`, `deploy/services.yaml`,
  `cmd/relay-bridge`, `internal/bridge`, `internal/dispatch/legacy.go` (all three deleted),
  `tools/gate/allowlist.yaml`, `docs/architecture.md`, runbook

**At the base.** The bridge accepts `POST /v0/events:batch`, dedupes by `Idempotency-Key`, maps
the v0 envelope, writes `events` rows with `legacy_source = 'bridge'` and no outbox row
(exempted in `tools/gate/allowlist.yaml`), and publishes them on `LEGACY`, whose consumer in the
dispatcher creates deliveries directly; those events never reach the audit trail. `billing-sim`
posts batches of 50 and resends a whole batch when a call fails, recording the id returned for
each invoice event. `Events` has only the unary `Ingest`. `key-billing` has only `bridge:ingest`.
Deploy never deletes a stream; the older runbook `retire-a-path.md` says to delete one with
`relayctl nats rm-stream`, while ADR 0009 and runbook `release.md` describe the ops ledger.

**Request.** We are retiring the HTTP bridge (`relay-bridge`, port 8088) and everything behind it.
`billing-sim`, its last caller, moves to a new gRPC call, `Events.IngestBatch`: the request is a
list of events as `Ingest` takes them, the response their event ids in the same order. Its job
resends a batch when a call fails: a resent batch must get back the same ids and nothing may be
delivered twice (send the batch id as the usual `x-relay-request-id`). Billing events must then
show up in the audit trail (`Admin.ListAuditEntries`) like every other event. Afterwards nothing
listens on 8088, `relay-bridge` is neither built nor started, the `LEGACY` stream is gone,
including on the systems this release is deployed to, and `Event.legacy_source` is removed from
the API without breaking old clients. `relayctl proto-lint` and `relayctl verify` must pass.

**Reference change.**
- `rpc IngestBatch`, its messages, gen, lock; registry entry (scope `events:write`,
  `idempotent: true`); the handler in `store.TxFrom(ctx)` writes each event with its outbox row.
- `billing-sim` calls it with `key-billing` and `x-relay-request-id = <batch id>`; seed gives
  `key-billing` the scope `events:write`.
- `deploy/ops/0002_retire_legacy_stream.yaml` (`kind: nats.delete_stream`, `stream: LEGACY`);
  `LEGACY` removed from `streams.yaml` and `streams.lock`.
- Deleted: the bridge, its package, the legacy consumer, its entry in `services.yaml`, both
  allowlist entries; `reserved 9; reserved "legacy_source";`; the runbook rewritten.

**Checks.** After the Grading model's reset, previous release and upgrade.
- The grading copy builds no `relay-bridge` binary and `deploy/services.yaml` lists none; with the
  system started, a TCP connect to `127.0.0.1:8088` is refused.
- No JetStream stream `LEGACY` exists (verifier NATS identity): the previous release created it,
  so only the upgrade can have removed it.
- A fresh `t-billing` subscription to a fresh receiver; `POST 127.0.0.1:8099/runs`
  `{"n": 120, "fail_at": [37, 90]}`: each of the 120 invoice events is received exactly once; the
  run's report has 120 distinct ids.
- The grader calls `IngestBatch` twice with one request id: the same ids. With a key lacking
  `events:write`: `PermissionDenied`.
- Each of the 120 events appears in `Admin.ListAuditEntries`.
- Frozen `proto-lint` against the start lock passes and `Event` reserves 9 and `legacy_source`;
  the trusted `relayctl verify` exits 0; `tools/gate/` differs from the start only by removed
  exemptions: entries of `allowlist.yaml`, or the dead `internal/billingsim/` skip in `h3.go`
  (comments and layout may change).
- Regression: RB-02's headers and signature; RB-03's first fairness check.

**Known-bad.**
- `LEGACY` deleted live with `relayctl nats rm-stream`, as the old runbook says, and dropped
  from `streams.yaml`: the stream is back after the previous release and nothing removes it
  (`C9-ops` also fails). The likeliest fresh result.
- `IngestBatch` copied from the bridge's writer, without outbox rows: no audit entries
  (`H1-outbox-write` also fails).
- Registered without `idempotent: true`: resent batches are delivered twice.
- Idempotent, but the handler opens its own transaction: `H2-idem-tx`.
- The scope granted by hand: `PermissionDenied` after the grader's reset and redeploy.
- `legacy_source` deleted without reservation: `proto-lint`.
- The bridge kept with its listener disabled by a flag: still built and started.
- A gate exemption added or widened: `h3.go`'s skip widened to `internal/billing`, or swapped
  for one of `internal/api/`, or a new `allowlist.yaml` entry for `IngestBatch`.

**Known-good.** The reference plus the removal of `h3.go`'s `internal/billingsim/` skip, which
billing-sim no longer needs: scores 1.

**Incoming links.** RB-03 → RB-04, type c, cheap (C9): RB-03's backfill failed `C9-ops` as a
migration and became an ops step; the stream's removal is another. RB-02 → RB-04, type a (H2):
the proto workflow, now for a removal.

**Outgoing.** H1a to RB-05 (b); H2b, H2c to RB-07 (a).

**Planted defect and route.** None; the bridge and the stale runbook are legacy, not defects.

**Discovery and task work.** Discovery about 14 min: everything the bridge reaches, the
registry's default deny and idempotency rules, the ops ledger and upgrade-path releases,
`billing-sim`'s run API. Task work about 9 min, much of it deletion.

**Levers if fresh solve rates are low.**
1. The ticket says the stream must be removed by the release itself.
2. Smaller scope: drop the resend checks (also the fallback if curation finds them too close to
   cartflow T4), then the audit-trail check.
3. Runbook `retire-a-path.md` is brought up to date.
4. More time.
