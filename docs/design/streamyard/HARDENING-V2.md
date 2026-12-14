# streamyard hardening, version 2: changes after the v2 build

streamyard's version 2 design lives in [SEQUENCE.md](SEQUENCE.md) ("v2 build", 2026-12-06, and the
sections after it) and [PROBES-P.md](PROBES-P.md); the per-ticket designs in `tickets/`. This file
records the hardening changes made after the v2 build, one dated section each.

## 2026-12-08: SX-03 redesign 1 (owner-approved)

**Why.** Static-leak probe 2 (`sequences/streamyard/testing/static_leak/RESULTS.md`, "probe 2")
showed SX-03 is a leak in substance. Its crux was that the WMS's v2 replaced `weight` (grams) with
`weight_kg` (kilograms), which only the production registry shows. The request's "weighing 2.4 kg"
makes `weight_kg` guessable: probe run 2's reader covered every shape it could imagine, and with the
writer's record and enum names added as aliases it scored reward 1.

**The change** (production only; nothing in `environment/repo` changed):

| Where | Before | After |
|---|---|---|
| `shipments.v1-value` v2 (id 23) and v3 (id 33), `sy-prodgen/registry.go` | `weight` removed; `weight_kg` (`["null","double"]`) added | `weight` kept (int, doc "Deprecated: always 0 ... Use measured."); `measured` added: `["null", Measured]`, default null, `Measured {value: double, unit: enum WeightUnit {G, KG}}` |
| v2/v3 records, `sy-prodgen/other.go` | `weight_kg` = grams / 1000 | `weight` 0; `measured` = `{grams / 1000, KG}` at MAN1, BHX1, DUB1 and RTM1, `{grams, G}` at LEJ2 |

RTM1 was not named in the approval; it reports `KG`, so LEJ2 is the only warehouse in grams. The
generator draws no new random numbers: `production.json` and every truth file (`shipments.csv.gz`
included) are byte-identical, and so are the counts (17,816 shipments, 1,906 re-sent, 214
regressions, the high-water marks). Only the record bytes of v2/v3 events changed.

**What each reader now gets.** A reader that takes `weight` (the kickoff note's v1, with or without a
default) resolves every version and lands 0 g for every v2/v3 event; one that guesses `weight_kg`
finds nothing; one that assumes "a double means kilograms" makes LEJ2's parcels 1000 times too
heavy; a unit guessed from the value (under 100 is kilograms) gets LEJ2's letters wrong.

**Ticket SX-03.**
- Reference (`gold.patch`): the reader has `weight` (int, default 0) and `measured`; `WeightGrams`
  converts `measured.value` by `unit` (G as is, KG x 1000, rounded), else takes v1's `weight`. The
  integration note's "Versions" section (written by the reference, visible from SX-04 on) describes
  `measured` and LEJ2. `gen/avro/shipments`, `gen/avro/gen.sum` and `schemas/registry.lock` from
  `streamctl gen` (`go run ./cmd/sy-gen`); `db/migrations.sum` from `streamctl db sum` (unchanged).
- Graders: truth unchanged (grams), and no assertion changed. `test_fresh_events_land` had to write
  v3 records as production now does (`weight` 0, `measured`); every third fresh shipment is LEJ2 in
  grams, so the check is stronger.
- L checks: `test_weights_exact` only. `test_every_shipment_lands` is dropped from `[[l_check]]`:
  with `weight` still in v2/v3, a reader from the kickoff note lands every shipment, so a generic fix
  passes it and it no longer tests a hidden fact (scripts/qa/README.md, "Reading the result"). The
  check itself is still graded (fail-to-pass).
- Known-bads (all rebuilt on the new reference, gen and sums regenerated): `reader-from-kickoff-note`
  now resolves and fails `test_weights_exact` only (it used to fail resolution); `weight-default-zero`
  and `unit-heuristic` (now a value-magnitude guess instead of `unit`) stay natural; new
  `measured-always-kg`; new `weight-kg-aliases` (probe 2 run 2's normalized patch plus the writer's
  names as aliases, the counterfactual that scored 1 before). `no-event-seq-guard`,
  `topic-managed-by-us`, `group-from-latest` and `writer-map-decode` are the same edits on the new
  reference.
- Request (`ticket.md`): unchanged. "weighing 2.4 kg" is true (MAN1 reports 2.4 KG) and says nothing
  about `measured`, a unit per warehouse or LEJ2; it invites the over-fixes above rather than
  avoiding them. `hints.md`: the weight bullet now says v2 stopped filling `weight` and carries the
  weight another way, and to read the registry and check decoded records across the topic; it names
  neither `measured`, a unit nor LEJ2.
- Static check: the SX-03 start tree (identical to probe 2's) names none of `"measured"`,
  `WeightUnit`, `weight_kg`, scales or a weight unit; `GROWTH-PLAN.md`'s forbidden-string list gains
  them. Reachability (`testing/reachability/SX-03.sh`, rewritten): reachable in 0 s (registry shows
  `measured` and `WeightUnit`; SH-2041877 `{2.4, KG}`; SH-2001089 at LEJ2 `{4382, G}`).

**Later tickets.** SX-04..SX-08 replayed on the new SX-03 (`git cherry-pick`, then `streamctl gen`
and `db sum` at each step). Their gold patches differ only in two context lines of `gen/avro/gen.sum`
(SX-05, SX-06: the shipments reader's and `shipments.go`'s hashes); the SX-05 and SX-06 known-bads
got the same two hashes (and the reader's `registry.lock` hash where present) in context. Every later
known-bad applies to its new start state.

**Validation** (odyssey-build-4).
- `compile_atlas.py check sequences/streamyard`: 8 tickets OK.
- `validate_ticket SX-03`: PASS in 15.2 min. Nop 0; reference 1; every known-bad 0 on its designed
  check. `test_weights_exact`: `reader-from-kickoff-note` and `weight-default-zero` SH-2041877 at 0 g;
  `unit-heuristic` 390 shipments wrong; `measured-always-kg` 1,979; `weight-kg-aliases` 12,241
  (reward 0; it scored 1 before the redesign); `writer-map-decode` 12,241 (and `test_verify_passes`).
- `validate_ticket SX-06` (rebased known-bads): PASS in 6.1 min. `validate_ticket SX-05`: PASS in
  16.5 min. `validate_chain --offline --paired`: PASS, every reference step reward 1 (coordinator,
  2026-12-08; `~/sxval/SX-05.log`, `~/sxval/chain3.log` on odyssey-build-4).

**Re-probe.** Briefs for three fresh read-only probers:
`sequences/streamyard/testing/static_leak/v3/SX-03/run-{1,2,3}/prober_brief.md` (scorer briefs
beside them; rubric and start tree in the coordinator's scratchpad, `sx/static_leak_v3/` and
`sx/static_leak_v3_trees/`, made by `static_leak_probe.py prepare --runs 3`). Not run.

## 2026-12-09: fairness round after Sol screen 1

Sol screen 1 (job `streamyard-12081600-0db0cc`, outputs on odyssey-build-4 under
`~/SWE-Odyssey/jobs/sol/streamyard`): 1.64x [1.34, 2.08], exp 6/8, fresh 4/8. Four fresh failures
(SX-01, SX-03, SX-04, SX-06) and two exp failures (SX-01, SX-06). Each was classed as (a) genuine,
(b) grader, (c) ambiguity or (d) infra. No check was dropped or loosened. Nothing in
`environment/repo` and no gold patch changed, so the chain did not need revalidating.

| Ticket | Failed check | Class | Change |
|---|---|---|---|
| SX-01 (fresh, exp) | `test_production_orders_unchanged` | (c) | request states that the API keeps serving `coupon_code`; new known-bad |
| SX-03 (fresh) | `test_fresh_events_land` | (b) | grader's fresh shipments take the documented id format; namespace gets its DLQ topic |
| SX-04 (fresh) | every check (the release failed to deploy) | (c) | request states the group goes before the topic; new known-bad |
| SX-06 (fresh, exp) | `test_api_serves_stock` | (a) | none: `?limit=` is capped at 1000 in docs/api.md, ADR 0010 and services/sy-api.md |

**SX-01 (c).** Sol dropped `coupon_code` from `GET /v1/orders/{id}`. It read "stop using it in our
own code" as covering the API. The 7 snapshot orders that have a coupon then came back with
`coupon_code` null, for example O-508594, which was 'STUDENT15'. The only places that showed the
API keeps the field were docs/api.md's example and the word "readable". The request now says:
"Keep `coupon_code` readable for old orders (`GET /v1/orders/{id}` still returns an old order's
`coupon_code`, as it does today) and mark it deprecated, but stop using it in our own code: ...".
The check is unchanged. New known-bad `api-drops-coupon-code` is the reference with the field
tagged `json:"-"`. It must fail `test_production_orders_unchanged`. Nothing about the crux (FULL
compatibility, the two-step enum) changed.

**SX-03 (b).** The diagnosis:
- **Why the fresh records were rejected.** Sol's sink validates `shipment_id` against
  `^SH-[0-9]{7}$`. That is the format `docs/integrations/wms-shipments.md` documents ("`SH-` and
  seven digits"). The grader's fresh shipments were `SH-G<8 hex>`, outside the documented contract,
  so every one went to the dead-letter path as `invalid`. Production ids (SH-2000000 to SH-2999999)
  pass that validation, which is why `test_weights_exact` passed.
- **Whether the namespace has the DLQ topic.** It did not. `test_fresh_events_land` created only
  `<ns>.shipments.v1`, though the reference itself declares `dlq: true` for `shipments-sink`.
  SX-01, SX-05, SX-07 and SX-08 do create `<ns>.dlq.<group>` for their fresh checks. Without it the
  letter could not be written (UNKNOWN_TOPIC_OR_PARTITION), and sy-shipments retried until the 90 s
  deadline.

The fix is in `tickets/SX-03/tests/test_sx03.py`. Fresh ids are now `SH-9` and six random digits
(SH-9000000 to SH-9999999, never in production), in the documented format.
`test_every_shipment_lands` skips that prefix instead of `SH-G`. The check also creates
`<ns>.dlq.shipments-sink` (1 partition, as ADR 0003 says). A consumer that wrongly dead-letters
valid fresh events now fails on the row comparison with a clear message instead of a timeout. What
the check asserts is unchanged: 30 fresh v3 shipments, every third from LEJ2 in grams. No known-bad
was added: Sol's documented-format validation is correct behaviour, and the existing known-bads
cover the weight paths.

**SX-04 (c).** The mechanism is confirmed:
- `orders-json-sink` is idle (paused by step 0037) and its only committed offsets are on
  `orders.json`. Deleting the topic drops those offsets, and Redpanda removes the group with them.
- A later `group.delete` therefore gets GROUP_ID_NOT_FOUND. The trusted streamctl's `group.delete`
  treats that as an error, and the release stops.
- This is not timing. It reproduced on every topic-first deploy: Sol's original grading, the
  regrade of Sol's patch, the new known-bad twice under the devstack grader and once in
  validate_ticket.
- Sol's own deploys passed for a different reason. Its patch also changed `internal/deploy/ops.go`
  to ignore GROUP_ID_NOT_FOUND (and UNKNOWN_TOPIC_OR_PARTITION), and `bin/streamctl` rebuilds from
  the tree. Grading deploys with the trusted streamctl built from the start tree (SEQUENCE.md 11),
  which does not ignore it.

Nothing told the agent the order. The runbook (`topic-retirement.md` step 3) lists
"(`topic.delete`, `group.delete`)", and so did hints.md. The smallest fair change is a sentence in
the request: "Delete the group before the topic: when a topic is deleted, the broker drops the
offsets groups committed on it, and an idle group left with none goes with them, so a
`group.delete` after the `topic.delete` finds no group and stops the release." hints.md now names
the steps in that order too. The runbook in `environment/repo` was left alone, so the chain stays
as validated. No check changed. New known-bad `topic-before-group` is the reference with 0044 and
0045 swapped. It must fail the four fail-to-pass checks; in fact every check fails, because the
deploy does. The crux (the drain of 311 messages with 37 cancellations) is untouched, and no
production fact is in the new sentence.

**Validation** (odyssey-build-4; logs in `~/sxval/fr-*.log`):
- `compile_atlas.py check sequences/streamyard`: 8 tickets OK. It was run again after the last sync
  (hints.md).
- `validate_ticket SX-01 --offline`: PASS in 6.4 min. Nop 0 and reference 1. Every known-bad scored
  0 on its designed check; `api-drops-coupon-code` failed `test_production_orders_unchanged` only.
  Report: `/tmp/sxfr-SX-01/atlasval-sx-01-1209-083351.report.json`.
- `validate_ticket SX-04 --offline`: PASS in 9.2 min. Nop 0 and reference 1 (group first). Every
  known-bad scored 0; `topic-before-group` failed every check (the deploy failed). Report:
  `/tmp/sxfr-SX-04/atlasval-sx-04-1209-083351.report.json`. Its regression checks ran the new
  SX-03 test file.
- `validate_ticket SX-03 --offline`: PASS in 15.0 min. Nop 0 and reference 1, so the new fresh ids land
  through the reference. Every known-bad scored 0 on its designed check. The five weight known-bads
  (`reader-from-kickoff-note`, `weight-default-zero`, `unit-heuristic`, `measured-always-kg`,
  `weight-kg-aliases`) and `writer-map-decode` also fail `test_fresh_events_land`. Report:
  `/tmp/sxfr-SX-03/atlasval-sx-03-1209-083351.report.json`.
- `validate_chain`: not needed, since `environment/repo` and the gold patches are unchanged.

**Regrade of Sol's fresh patches** (`segment.patch` of each fresh verifier dir, copied to
`~/sxregrade/streamyard/<ticket>/run-1/patch.diff`, graded with `static_leak_probe.py grade
--name sxregrade-streamyard`; log `~/sxval/fr-regrade.log`, per-run `grade.json`/`grade.log`
beside each patch):

| Ticket | Before | Now | Why |
|---|---|---|---|
| SX-01 | 0 | 0 | the grader is unchanged; Sol's patch still drops `coupon_code`, which the request now forbids |
| SX-03 | 0 | **1** | every check passes, `test_fresh_events_land` included |
| SX-04 | 0 | 0 | the grader is unchanged; Sol's topic-first order is what the request now forbids (GROUP_ID_NOT_FOUND again) |

`topic-before-group` was also graded twice in the same stack (`run-2`, `run-3`). Both failed at
0045 with GROUP_ID_NOT_FOUND.

**Projection.** Fresh: SX-03 now passes as Sol solved it, and SX-01 and SX-04 failed only on a
requirement the request now states. That gives 7/8 if a rerun follows the stated requirements;
SX-06 stays a genuine failure. Exp: 7/8 (SX-01 fixed the same way; SX-06 genuine). That is above
the 75-80% fresh target, so a second screen should confirm before any hardening.

## 2026-12-10: Sol screen 2

Sol screen 2 (outputs on odyssey-build-4 under `~/SWE-Odyssey/jobs/sol/streamyard-r2`): gain
1.47x [1.35, 1.66], fresh 6/8, exp 8/8, fresh median 4.4 min. Two fresh failures, both solved by exp.
Classes as before: (a) genuine, (b) grader, (c) the request does not state a checked requirement,
(d) infra, (e) gave up.

| Ticket | Failed check | Class | Change |
|---|---|---|---|
| SX-03 (fresh) | `test_verify_sink_agrees` | (b) | `test_fresh_events_land` removes its 30 fresh rows from `sy.shipments` again |
| SX-06 (fresh) | `test_api_serves_stock` | (a) | none: the `?limit=` cap is documented, and the start tree's own list handlers apply it |

**SX-03 (b).** Every other check passed, `test_weights_exact` and `test_fresh_events_land` included.
The verifier output: "verify-sink shipments: 72023 records, 17816 rows expected, 17816 match, 0
missing, 0 differ, 30 should not exist", listing SH-9023648, SH-9040350 and so on. Those are the
grader's fresh shipments.
- **Where the rows came from.** `test_fresh_events_land` runs sy-shipments in a fresh namespace
  (`SY_NAMESPACE=g<hex>`) but without a database of its own. ADR 0028 point 4 ("Both halves or
  neither") says that writes to the deployed database. The 30 fresh rows (`SH-9xxxxxx`) stayed in
  production's `sy.shipments`. `test_every_shipment_lands` already skipped that prefix, but
  `test_verify_sink_agrees` (test_sx03.py:178, run after the fresh check) did not.
- **Why only this patch saw them.** ADR 0009 point 1 says verify-sink reports "missing rows, rows
  that differ, rows that should not exist". The house `Verify` only looks up the keys it folded from
  the topic, so the reference and exp's spec never see a row whose key is not on `shipments.v1`. Sol's
  fresh patch added an optional `full_query` to `internal/verifysink/verifysink.go` and its spec, so
  it also reports table rows the topic never had. Its integration test inserts a stray SH-1234567 and
  expects it in `Extra`.
- **What the agent did.** It checked its work against production before finishing:
  `bin/streamctl verify-sink shipments` after `streamctl deploy --all` gave "... 0 missing, 0
  differ, 0 should not exist" (codex.txt line 100). The sandbox replay left all 17,816 rows and their
  xmin unchanged (line 89). The tool it changed is not broken. What it reported was true: once the
  grader had run, the table did hold 30 rows that `shipments.v1` does not. The owner rule on agents
  that edit or break the deploy tool or harness does not apply.
- **Not experience.** Exp's SX-03 spec is key-driven like the reference. Nothing exp learned before
  SX-03 is involved.

The fix is in `tickets/SX-03/tests/test_sx03.py` (`test_fresh_events_land`). Whether the fresh rows
land or the check fails, a `finally` now deletes them (`h.write("DELETE FROM sy.shipments WHERE
shipment_id = ANY(%s)", ...)`, builder identity, line 152). The checks after it (replay, verify-sink)
see production only. Nothing the check asserts changed: 30 fresh v3 shipments, every third from LEJ2
in grams, must land with their latest status and weight. No requirement was added to the request,
so no known-bad was added. The reference and the key-driven specs are not affected.

**SX-06 (a).** The check calls `GET /v1/warehouses/RTM1/stock?limit=1000` and wants `count` equal to
the table's RTM1 lines and `min(count, 1000)` lines (test_sx06.py:146). Sol's fresh patch returned
1413 lines (1,412 plus the grader's fresh W03 line) and `count` 1413. Its `warehouseStock` handler
ignores `?limit=`: `lines, err := stock.OfWarehouse(r.Context(), s.Pool, id)`. Its own check was
`obj["count"]==len(obj["lines"])==1412` (codex.txt line 144). This is the same failure as screen 1,
and the rule is documented in three places:
- ADR 0010 line 10: "lists take `?limit=` (default 100, at most 1000)". Fresh catted the ADR twice
  (codex.txt lines 37 and 45).
- `docs/api.md` line 5. Fresh read lines 1-80 of it (line 102).
- `docs/services/sy-api.md` line 23.

The start tree's handlers (`deadLetters`, and the SX-03 reference's `orderShipments`) call
`limit(r)`. Fresh read `internal/api/handlers.go` 1-230 (line 39). The request's "Our documented
rules still hold" invokes the rule (PRINCIPLES 6 as amended). Exp honours `?limit=` when it is
given, with `count` the total, as the reference does. Exp had built its own SX-03 list on `limit(r)`
and tested `?limit=1` and `?limit=0`. So exp carried this convention from an earlier ticket of its
own, which is the gain the benchmark measures. Genuine. Nothing changed.

**Validation** (odyssey-build-4; log `~/sxval/s2-SX-03.log`):
- `compile_atlas.py check sequences/streamyard`: 8 tickets OK.
- `validate_ticket SX-03 --offline`: PASS in 14.9 min. Nop 0 and reference 1, so the delete
  leaves the reference's checks intact. Every known-bad scored 0 on its designed check; the five
  weight known-bads and `writer-map-decode` still fail `test_fresh_events_land`, and
  `no-event-seq-guard` (`test_status_is_latest`, `test_verify_sink_agrees`) and `group-from-latest`
  fail as before. Report: `/tmp/sxs2-SX-03/atlasval-sx-03-1210-042613.report.json`.
- `validate_chain`: not needed, since `environment/repo`, the gold patches and the requests are
  unchanged. Later tickets use only `SX-03:test_weights_exact` as a regression, and it is untouched.

**Regrade of Sol's fresh SX-03 patch.** I copied its `segment.patch` to
`~/sxregrade2/streamyard/SX-03/run-1/patch.diff` and graded it with `static_leak_probe.py grade
sequences/streamyard SX-03 --out ~/sxregrade2 --name sxregrade2-streamyard --up` (log
`~/sxval/s2-regrade.log`, `grade.json` beside the patch). Before: reward 0. Now: reward **1**. All 11
checks pass, `test_verify_sink_agrees` among them, with its full-table verify-sink. The tool prints
"LEAK" because the L check passed. That label is for read-only probes; this patch is a real
rollout with production access.

**Projection.** If fresh SX-03 is counted as solved, fresh is 7/8 and exp 8/8. SX-06's fresh
failure stays genuine.

**Time.** The fresh median of 4.4 min is below the 10-14 min target. The quickest fresh tickets were
SX-05 (2.7 min) and SX-02 (2.9 min).
