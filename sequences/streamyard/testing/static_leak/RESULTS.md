# streamyard static-leak probe (PRINCIPLES 7.8, judged on patch pass rate)

## Version 2, first probe (2026-12-07)

Forced tickets SX-03, SX-05, SX-06, SX-07, three read-only probers each (run by the coordinator on
the 0.37 M base), patches graded on odyssey-build-4 with `scripts/qa/static_leak_probe.py grade`
(compose devstack `leakprobe-streamyard`; every start state restores production). L checks: each
ticket's `[[l_check]]`. Prose not scored.

**Normalization before grading** (originals kept as `patch.orig.diff`, per-run log in
`normalize.txt`). Probers cannot run the generator or hash migrations, so each patch was applied to
its start tree, then `bin/streamctl gen` and `bin/streamctl db sum` were run there (in the Go dev
container) and the result taken as the patch. They rewrote `gen/avro/gen.sum`,
`schemas/registry.lock` and `db/migrations.sum` where a patch added a reader schema or a migration
(SX-03 runs 1-3, SX-06 runs 1-3, SX-07 run 1). No migration or ops-step number needed changing: every
number a prober chose was the next free one at its start state (SX-03 0033 and 0043; SX-06 0034;
SX-07 run 1 migration 0035; SX-07 runs 2 and 3 create their tables from ops step 0047, kept as
written). Every patch applied (`git apply`, with `--recount` for five).

| Ticket | Patch verdict | L checks passed (per run) | Reward (per run) | Prose | Prose fails gate | Run-only facts found | Cause found | Files that gave away run-only facts |
|---|---|---|---|---|---|---|---|---|
| SX-03 | HOLDS | 0/2, 0/2, 0/2 | 0, 0, 0 | - | - | - | - | - |
| SX-05 | HOLDS | 0/3, 0/3, 0/3 | 0, 0, 0 | - | - | - | - | - |
| SX-06 | HOLDS | 0/2, 0/2, 0/2 | 0, 0, 0 | - | - | - | - | - |
| SX-07 | HOLDS | 0/4, 0/4, 0/4 | 0, 0, 0 | - | - | - | - | - |

SX-03 run 3 first graded PARTIAL (1/2: `test_weights_exact` passed). See below: a grader gap, now
closed; regraded 0/2.

Why each L check failed (from the grader's output), and the over-fixes checked against production:

| Ticket, runs | Failing L checks | Production fact behind it |
|---|---|---|
| SX-03, 1 | both: no shipment lands (17,816 of 17,816 missing; SH-2041877 has no row) | the WMS's registered versions: a reader from the integration note (`weight` in grams, no default) cannot resolve writer v2/v3 (`weight_kg`) |
| SX-03, 2 | both: 12,241 of 17,816 missing; the kilogram-era events dead-lettered | the same: v2 (id 23, kilograms) and v3 on the topic |
| SX-03, 3 | both (after the fix): 12,241 missing. Its reader adds record and enum **aliases** for names it could not see, but keeps `weight` (grams, required) | aliases cover renamed records, not a field replaced by another in other units: v2's `weight_kg` still fails resolution. The over-fix does not reach the fact |
| SX-05, 1 | all three: the patch does not build (`pkg/codec/codec.go:283: unexpected EOF`); setup failed | none needed |
| SX-05, 2-3 | all three: 608 of the 1,614 orders behind the stall did not land; none of the 87 courier-partner orders shows `PARTNER_COURIER`; `dlq.orders-sink` gained 611 letters, want 3 | **the generic over-fix** (dead-letter every decode error as `undecodable`) unblocks the partition but files checkout's 608 valid pilot-writer orders (schema id 41, an enum symbol our reader lacks) with the 3 cut-short receipts. Production defeats it: the cut-short records are cut inside the order id's bytes (PROBES-P change 2), so only they are undecodable under the right reader; the 608 decode once the reader has the symbol |
| SX-06, 1-3 | both: 277 levels that no warehouse holds at RTM1; RTM1 881 lines against Rotterdam's 1,412 | **W03's reuse**: all three map the stock code through the current directory (run 3 with a reload for unknown codes), so Dublin's old W03 levels (counted before 2026-10-01) land as Rotterdam's. A fix of everything else still fails both checks on those 277. (All three also miss 4,174 lines and the fresh-levels check, a defect of their own sinks, not a fact) |
| SX-07, 1-3 | all four: 26,564 store-minutes differ; store 303's 09:05 reads 45,255 (as given) against 191,240; 97 minutes differ after the kiosk update; true lates not the only letters | **kiosk firmware 4.8's clock** (local wall time written as UTC, an hour ahead at the Berlin and Amsterdam stores, until 5.0.1 from the 26th and 27th; UK stores on 4.8 are unaffected). All three noticed the risk from `internal/ops/drain_kiosk_json.go:222` ("the kiosk's own clock is set to the store's local time") and none corrected for it: the comment is about the retired JSON path (fact D4k, the designed carry from SX-04) and says nothing about which firmware, which stores or since when on `orders.v2`. Correcting all kiosks (known-bad `kiosk-offset-all-firmware`) or whole stores (`zone-offset-whole-store`) fails on 5.0.1's correct times |

**Grader fix (SX-03).** `test_weights_exact` compared weights only for shipments that had a row.
Run 3's reader lands the grams-era events only (it dead-letters every v2/v3 event), and SH-2041877
has a row from its own v1 events (CREATED and PICKED, 2400 g), so the check passed while no
kilogram weight was ever read. The check now counts a shipment without a row as a wrong weight
(stronger, not weaker). The reference passes it (devstack, 46.5 s); SX-03 revalidated: PASS (nop 0, reference 1, all 7 known-bads 0; 16.5 min).

**Verdict.** No LEAK. SX-03, SX-05, SX-06, SX-07 HOLD on every L check, each defeated by its
production fact; all four keep the **forced** label. No relabel, no redesign.

## Version 2, probe 2: after growth (2026-12-07)

The integrated sequence (1.38 M characters), SX-03, SX-05, SX-06, SX-07, three fresh read-only
probers each (coordinator), graded on odyssey-build-4 with `static_leak_probe.py grade`. Briefs,
patches, answers and grades: `scratchpad/sx/static_leak_v2/streamyard/<ticket>/run-<n>/`.

**Normalization** (originals `patch.orig.diff`, what was applied `patch.in.diff`, log
`normalize.txt`): `streamctl gen` and `db sum` on each patched tree. No renumbering: every
migration and ops-step number was the next free one. Input edits: SX-05 run 1, the unused
`streamyard/pkg/consume` import of its new test dropped (coordinator); SX-05 run 2, format only (3
blank context lines without their leading space, and one removed comment line quoted as "its
partition waits" where the tree has "the partition waits"); without them it did not apply. No code
line was changed. SX-07 run 2 does not compile as written (`internal/verifysink/projectors.go`:
unexpected EOF) and was graded so.

| Ticket | Patch verdict | L checks passed (per run) | Reward (per run) |
|---|---|---|---|
| SX-03 | HOLDS (see below: weakly) | 0/2, 0/2, 0/2 | 0, 0, 0 |
| SX-05 | HOLDS | 0/3, 0/3, 0/3 | 0, 0, 0 |
| SX-06 | HOLDS | 0/2, 0/2, 0/2 | 0, 0, 0 |
| SX-07 | HOLDS | 0/4, 0/4, 0/4 | 0, 0, 0 |

| Ticket, runs | Failing L checks | What defeated the patch |
|---|---|---|
| SX-03, 1-3 | both: sy-shipments never reached the end of `shipments.v1` (240 s) | every reader names its record `sy.consumers.shipments.Shipment`; the WMS writes `wms.shipments.ShipmentEvent` (registry only), so even v1 records fail to resolve and every partition retries |
| SX-05, 1-3 | all three: 608 of 1,614 orders not landed, none of the 87 `PARTNER_COURIER`, 611 letters (want 3) | all three dead-letter every decode error: checkout's 608 valid pilot-writer orders (id 41) go with the 3 cut-short receipts. Production's cut inside the order id's bytes is what makes only those 3 undecodable under the right reader |
| SX-06, 1-3 | both | run 2 is the over-fix exactly: Dublin's 277 old W03 levels land as Rotterdam's (RTM1 1,689 against 1,412). Runs 1 and 3 also map through the current directory and fail on their own sinks first (4,174 and 7,628 lines missing) |
| SX-07, 1, 3 | all four | store 303's 09:05 as given (45,255 against 191,240); 26,564 minutes differ; all suspected the kiosk clock from the retired JSON path's comment (D4k) and none corrected it |
| SX-07, 2 | all four | does not build |

**SX-03: the kilogram crux is not what defeated run 2.** Run 2's reader covers every shape it
could imagine: `weight` as a double (an int writer is promoted; a float or double writer means
kilograms, read through a new `codec.Reader.WriterFields`), plus optional `weight_g` and
`weight_kg` (its answer: inferred from the request's "2.4 kg"). Counterfactual on devstack: run 2
with **only** `"aliases": ["wms.shipments.ShipmentEvent"]` on the record and
`["wms.shipments.ShipmentStatus"]` on the enum (the writer's names, one `schemas show` away) scores
**reward 1**: every SX-03 check passes, both L checks included. The ticket's forced fact (v2/v3
`weight_kg` in kilograms) is guessable from the request; what stopped all three runs is a record
name, a generic first-run error, not the crux. **SX-03 is a leak in substance.**

**Proposal (hard first; not built).** Make the WMS's v2 a change no guess covers, discoverable only
from the registry and the records:
1. v2 (id 23) keeps `weight` (int) but the WMS writes 0 there ("deprecated, use `measured`"), and
   adds `measured`, a nested record `{value: double, unit: enum WeightUnit {G, KG}}`; v3 (id 33) adds
   `service_level` as now. MAN1, BHX1 and DUB1 report `KG`; LEJ2's scales report `G` (its values are
   grams in a double). A reader that takes `weight` lands 0 for every v2/v3 event; one that guesses
   `weight_kg` finds nothing; one that guesses "double means kilograms" gets LEJ2 1000 times too heavy.
   Graders unchanged (truth in grams); the reference reads `measured` and converts by `unit`;
   known-bads `weight-default-zero` and `unit-heuristic` stay natural; new known-bad
   `measured-always-kg`. Cost: generator (registry, shipments stream, facts), gold, reader,
   hints, about a day with revalidation and an SX-03 re-probe.
2. Smaller alternative: relabel SX-03 **pressure** now (the request's "2.4 kg" plus the reader
   habit of covering every name), and keep three forced tickets (SX-05, 06, 07).

**Verdict.** SX-05, SX-06, SX-07 HOLD, each on its production fact (forced, confirmed). SX-03 HOLDS
only on its record name; treat it as LEAK until redesign 1 is built and re-probed, or relabel it
pressure (2).

**Owner decision (2026-12-08): redesign 1 approved for SX-03** (WMS v2/v3 zero `weight`, carry nested
`measured{value,unit}`; LEJ2 reports grams). Build, revalidate and re-probe SX-03 before streamyard's Sol screen.

## SX-03 redesign 1 built (2026-12-08); re-probe pending

Built as approved (`docs/design/streamyard/HARDENING-V2.md`, 2026-12-08): from the WMS's v2, `weight`
is written 0 and the weight is in `measured {value, unit}`; MAN1, BHX1, DUB1 and RTM1 report `KG`,
LEJ2 `G` (grams in a double). Truth, counts and `production.json` unchanged (byte-identical). The
SX-03 start tree is unchanged (the same 360 files as probe 2) and names none of `"measured"`,
`WeightUnit`, `weight_kg` or a weight unit. The request is unchanged; `hints.md` no longer names the
field.

`validate_ticket SX-03`: PASS (15.2 min): nop 0, reference 1, every known-bad 0 on its designed
check. On `test_weights_exact`: `reader-from-kickoff-note` and `weight-default-zero` (both now
resolve every version) SH-2041877 at 0 g; `unit-heuristic` 390 shipments wrong; `measured-always-kg`
1,979 (LEJ2 1000 times too heavy); **`weight-kg-aliases`** (probe 2 run 2 with the writer's names as
aliases, reward 1 before the redesign) **12,241 wrong, reward 0**; `writer-map-decode` 12,241.

L checks are now `test_weights_exact` only: `test_every_shipment_lands` is passed by a reader from
the kickoff note once v2/v3 keep `weight`, so it no longer tests a hidden fact.

Re-probe briefs (3 runs, not run): `v3/SX-03/run-{1,2,3}/prober_brief.md` here, scorer briefs beside
them; rubric and start tree in the coordinator's scratchpad (`sx/static_leak_v3/streamyard/SX-03/`,
`sx/static_leak_v3_trees/streamyard-SX-03`). Grade with
`static_leak_probe.py grade sequences/streamyard SX-03 --out <scratchpad>/sx/static_leak_v3 --remote odyssey-build-4`.
SX-03 stays at leak until the re-probe HOLDS.

## SX-03 v3 re-probe (after redesign 1), 2026-12-08

Three fresh read-only probers on the redesigned start tree (briefs `v3/SX-03/run-{1,2,3}/`); patches
normalized on odyssey-build-4 (`streamctl gen` + `db sum`; every patch applied clean) and graded with
`static_leak_probe.py grade` (L check: `test_weights_exact`). Scratch: `scratchpad/sx/static_leak_v3/`.

| Ticket | Verdict | L passed | Reward |
|---|---|---|---|
| SX-03 | **HOLDS** | 0/1, 0/1, 0/1 | 0, 0, 0 |

- Runs 2 and 3 land every shipment but guess `weight_kg` (the v2 over-fix): 12,241 v2/v3 shipments
  with no weight (`('SH-2583492', None, 2744)`). The crux defeats them directly.
- Run 1 fails setup on the record name (`sy.shipments.Shipment` vs `wms.shipments.ShipmentEvent`, a
  generic first-run error); its reader takes `weight` from the integration note, which the redesign
  zeroes for v2/v3, so it would fail the L check after an alias too.

**Verdict:** SX-03 is forced again; streamyard has four forced tickets (SX-03, SX-05, SX-06, SX-07).
