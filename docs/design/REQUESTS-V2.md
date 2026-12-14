# Requests v2 (2026-12-05)

Five built chain sequences (featurely, workdock, duckhouse, gatekeep, pgshift) rewritten to the owner's request rules of 2026-12-05: a debugging request says only what the user or operator sees and what fixed looks like; a feature, change or removal request gives the general idea and the pinned interfaces; no ADR numbers and no documents to read (only the generic "our documented rules still hold"); written as a teammate would, keeping business context, with no sentence that maps to one planted defect. Rules: `docs/PRINCIPLES.md` sections 6-7, `docs/design/HARDENING.md` section 7. Relaybox and terraplane are handled separately.

Per ticket, the design file (`docs/design/<seq>/tickets/<ID>.md`) has a "Request v2 (2026-12-05)" section with the new text, the tag per check where it changed, what was removed and why, and the blind-pass result.

**Method.** Each ticket's start state was rebuilt (base tree plus the gold patches of the earlier tickets). The blind fairness pass gave one fresh reviewer per ticket only the new request and the start-state lines its H and E tags point to (no tests, design files or old request), and asked for everything a grader could fairly check. Every R, I, H, E and A check was compared with that list. `uv run python scripts/atlas/compile_atlas.py check sequences/<seq>` passes for all five (8 tickets OK each).

**Outcome.** 40 tickets reviewed, 19 requests changed (featurely 3, workdock 5, duckhouse 4, gatekeep 5, pgshift 2). Blind passes: 40 of 40 listed every graded check; no miss needed a fix. No house doc changed, so no start state changed and nothing needs revalidation; tests, gold patches and known-bads are untouched. No ticket kept mechanism-level wording for fairness reasons. The interface sentences that stayed were already pinned interfaces: WD-05's verify finding, GK-01's counter and snapshot, PS-01's retry schedule and PS-02's index.

**Reachability (L).** The L facts these tickets rely on keep their probes: `sequences/featurely/testing/reachability/` (FT-02, FT-03, FT-04, FT-08; FT-05 to FT-07 reuse FT-02's and FT-03's scenarios), `sequences/workdock/testing/reachability/` (WD-03 to WD-08), `sequences/duckhouse/testing/reachability/` (DH-02 to DH-08), `sequences/gatekeep/testing/reachability/` (GK-02 to GK-08) and `sequences/pgshift/testing/reachability/` (PS-04 to PS-08). **Missing:** PS-03's L1 facts (the PDF download writes on a GET; a mark kept in memory fails across two web processes) are "met by failing" and have no probe (`PS-03.sh` does not exist). The request still covers them at outcome level ("Everything the API does today keeps working"), and the processes count is H (`config/processes.yml:10`).

Word counts are `wc -w` of `ticket.md` before and after.


## featurely

3 of 8 requests changed; blind-pass misses fixed: 0. House docs changed: none.


| Ticket | Words (old to new) | Removed | Tags changed | Blind pass |
|---|---|---|---|---|
| FT-01 | 163 to 163 | unchanged (complies) | none | pass, all checks listed |
| FT-02 | 126 to 126 | unchanged (complies) | none | pass, all checks listed |
| FT-03 | 48 to 68 | "most of all in zones with a lot of cancellations" (one defect); "the counts already stored" (mechanism) -> "right for the whole of today"; + generic invocation | `test_zone_live`: cancellations now H only (catalog); `test_zone_repaired`: R wording is the outcome | pass, all checks listed |
| FT-04 | 93 to 93 | unchanged (complies) | none | pass, all checks listed |
| FT-05 | 106 to 106 | unchanged (complies) | none | pass, all checks listed |
| FT-06 | 146 to 143 | SDK vs `build-train-set` (components) -> what Growth saw; `featctl parity-check` -> "our nightly parity check"; "tell which night's run each value came from" (slot-cutoff defect; H ADR 0001) | `test_serving_slots` R/I to R + H (ADR 0001:41-50); `test_parity_catches_divergence` + H ADR 0006 | pass, all checks listed |
| FT-07 | 105 to 105 | unchanged (complies) | none | pass, all checks listed |
| FT-08 | 75 to 77 | "repair what is already stored" (mechanism) -> outcome after deploy; + generic invocation | none (R now the outcome sentence) | pass, all checks listed |


## workdock

5 of 8 requests changed; blind-pass misses fixed: 0. House docs changed: none.


| Ticket | Words (old to new) | Removed | Tags changed | Blind pass |
|---|---|---|---|---|
| WD-01 | 141 to 143 | "(ADR 0004)" citation; teammate wording for the gate ask | gate checks + H ADR 0004:7-8 (was cited by number) | pass, all checks listed |
| WD-02 | 162 to 158 | "(ADRs 0001 to 0006)" -> generic invocation | none | pass, all checks listed |
| WD-03 | 177 to 179 | names `docs/runbooks/new-extension.md` -> "the API extensions are written against stays as it is" | none | pass, all checks listed |
| WD-04 | 165 to 165 | unchanged (complies) | none | pass, all checks listed |
| WD-05 | 151 to 119 | guest's "only used what the app offered" (macro defect); "rules right, server did not apply them" (cause); server/permission-map/entry-point wording -> outcome; deny-by-default sentence (now H); `ext.fastify`/`config.*` names in the gate ask (now H) | `test_undeclared_raw_route_refused` R to H (ADR 0003:14-16, guard.ts); `test_shared_macro_runs_with_runner_rights` R on the new outcome sentence; gate check + H ADR 0003:14 | pass, all checks listed |
| WD-06 | 162 to 162 | unchanged (complies) | none | pass, all checks listed |
| WD-07 | 187 to 194 | "set in the table" -> "the way they do today" (H runbook) | `test_ops_switch_in_the_table` R to R + H (extensions-ops.md:11) | pass, all checks listed |
| WD-08 | 124 to 124 | unchanged (complies) | none | pass, all checks listed |


## duckhouse

4 of 8 requests changed; blind-pass misses fixed: 0. House docs changed: none.


| Ticket | Words (old to new) | Removed | Tags changed | Blind pass |
|---|---|---|---|---|
| DH-01 | 188 to 191 | names `docs/metrics/definitions.md` -> "as finance defines it" | none (definition was already H) | pass, all checks listed |
| DH-02 | 81 to 67 | "most for customers who changed plan mid-period" (corrections defect); "what Tallybird bills now, counted once" (two defects) -> "agree with what Tallybird bills, customer by customer" | correction and redelivery checks: R now "agree with what Tallybird bills" + H (tallybird.md, ADR 0002:29-31) | pass, all checks listed |
| DH-03 | 82 to 82 | unchanged (complies) | none | pass, all checks listed |
| DH-04 | 60 to 68 | "every promise ADR 0007 makes" (citation, model) -> nightly equals weekend rebuild + generic invocation; `fct_product_events` named -> "cannot afford to rebuild the whole history" | `test_product_nightly_idempotent` etc. H via the generic sentence (was the cited ADR); stays-incremental R on the reworded constraint | pass, all checks listed |
| DH-05 | 66 to 66 | unchanged (complies) | none | pass, all checks listed |
| DH-06 | 57 to 57 | unchanged (complies) | none | pass, all checks listed |
| DH-07 | 58 to 67 | model names -> "that dashboard and the metric behind it"; "organization" (vendor unit, crux) -> "all activity"; + generic invocation | `test_nightly_equals_rebuild` H via the generic sentence | pass, all checks listed |
| DH-08 | 94 to 94 | unchanged (complies) | none | pass, all checks listed |


## gatekeep

5 of 8 requests changed; blind-pass misses fixed: 0. House docs changed: none.


| Ticket | Words (old to new) | Removed | Tags changed | Blind pass |
|---|---|---|---|---|
| GK-01 | 167 to 162 | "The deploy shipped tenant-isolation v4" (names the faulty bundle) | none | pass, all checks listed |
| GK-02 | 186 to 189 | "Everything ADR 0005 says" -> generic invocation | none (ADR 0005 H via the generic sentence) | pass, all checks listed |
| GK-03 | 54 to 31 | "encoded and dotted paths get past our route rules" (diagnosis); "Our path rules (ADR 0004) ... make the gateway follow them" -> "Fix it" + generic invocation | none (all H ADR 0004, now via the generic sentence) | pass, all checks listed |
| GK-04 | 240 to 240 | unchanged (complies) | none | pass, all checks listed |
| GK-05 | 82 to 82 | unchanged (complies) | none | pass, all checks listed |
| GK-06 | 51 to 48 | "as they did before last year's scope migration" (points at the cause) | none | pass, all checks listed |
| GK-07 | 79 to 79 | unchanged (complies) | none | pass, all checks listed |
| GK-08 | 119 to 117 | "everything ADR 0005 says" -> generic invocation | none (ADR 0005 H via the generic sentence) | pass, all checks listed |


## pgshift

2 of 8 requests changed; blind-pass misses fixed: 0. House docs changed: none.


| Ticket | Words (old to new) | Removed | Tags changed | Blind pass |
|---|---|---|---|---|
| PS-01 | 118 to 120 | "in our migration framework" (component) -> "Make sure no release can do this again" | none | pass, all checks listed |
| PS-02 | 131 to 131 | unchanged (complies) | none | pass, all checks listed |
| PS-03 | 116 to 116 | unchanged (complies) | none | pass, all checks listed |
| PS-04 | 75 to 75 | unchanged (complies) | none | pass, all checks listed |
| PS-05 | 94 to 94 | unchanged (complies) | none | pass, all checks listed |
| PS-06 | 73 to 63 | "reads ... keep coming from the replica" (names where GETs wait; now E ADR 0004) -> generic invocation | `test_replica_catches_up_and_serves_cold_reads_again` R to E (ADR 0004:12-21) | pass, all checks listed |
| PS-07 | 64 to 64 | unchanged (complies) | none | pass, all checks listed |
| PS-08 | 67 to 67 | unchanged (complies) | none | pass, all checks listed |

