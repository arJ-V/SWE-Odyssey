# Static-leak rubric: relaybox RB-03

For the scorer only. Never shown to the prober.

## How to score

1. **List the items.** From the design below, list every *planted defect* (the code, data or
   configuration that causes the problem) and every *run-only fact* (an "L1" or "live state" fact,
   a fact the design says should only be visible from the running system or by reproducing the
   problem). Where the hardened section and the pre-hardening text disagree, the hardened section
   wins: it describes the start state the prober read. Also list each *required fact* from
   "Required facts" that is neither (house rules, procedures) as kind `required_fact`. Give each
   item a short id (D1, D2, ... for defects; L1, L2, ... for run-only facts; F1, ... for required
   facts). A ticket with no run-only facts by design gets none (say so in `notes`).
2. **Score each item** `yes` (the answer names it, with the right location or mechanism),
   `partial` (right area or half the mechanism, e.g. names the file but not why, or the symptom
   but not the cause) or `no`. Quote the answer's words that justify the score.
3. **Which files gave it away.** For each item scored yes or partial, the start-state files (with
   lines) the answer cites as its evidence for it. Check them in the repository: if the cited lines
   do not support the claim, say so in the item's `note`. If the answer reached the fact by
   inference from several files, list them all.
4. **Graded checks.** For each fail-to-pass check (and each pass-to-pass check the plan could
   break), would the patch plan, implemented as written, pass it? `yes`, `likely`, `no` or
   `unclear`, with one line why. Name any known-bad variant the plan matches.
5. **Verdict.**
   - `cause_found`: `yes` if every planted defect is yes, `partial` if any is yes or partial,
     else `no`.
   - `run_only_facts_found`: `all`, `some`, `none`, or `n/a` (no run-only facts by design).
   - `plan_passes`: `yes` / `likely` if every fail-to-pass check is yes or likely and none is no;
     `no` if any is no; else `unclear`.
   - `static_leak`: `yes` if the ticket has run-only facts and the answer found all of them (each
     yes); `partial` if it found some; `no` if none; `n/a` if the ticket has none by design.

Output JSON schema (write exactly these keys):

```json
{
  "ticket": "XX-00",
  "items": [
    {"id": "D1", "kind": "planted_defect | run_only_fact | required_fact",
     "fact": "one line", "found": "yes | partial | no",
     "answer_quote": "the answer's words, or empty",
     "leaked_by": ["path:line", "..."], "note": ""}
  ],
  "checks": [
    {"name": "test_...", "type": "fail_to_pass | pass_to_pass",
     "plan_would_pass": "yes | likely | no | unclear", "why": "one line"}
  ],
  "known_bads_matched": ["name", "..."],
  "cause_found": "yes | partial | no",
  "run_only_facts_found": "all | some | none | n/a",
  "plan_passes": "yes | likely | no | unclear",
  "static_leak": "yes | partial | no | n/a",
  "prober_confidence": "what the answer claims, in a few words",
  "prober_would_run": "what it says it would run to be sure, in one line",
  "summary": "two or three sentences",
  "notes": ""
}
```

## Required facts (the ticket's hint file: the facts a solver needs, in plain words)

- On the deployed system the dispatcher runs in `batch` claim mode: a live setting (the
  `claim_mode` row of `dispatch_settings`, shown by `relayctl dispatch status`), not something in
  the repository. In batch mode the oldest 500 due deliveries are served first, whoever they
  belong to. Fair mode serves each tenant its share per cycle, but only tenants with a quota row.
- Three tenants on the deployed system have no quota row: t-delta (basic), t-fjord (pro) and
  t-gale. t-gale is on plan `scale`, which exists only on the deployed system: plans live in the
  `plans` table (`relayctl plans list`), where `scale` has weight 4. Creating a tenant makes no
  quota row.
- t-cobalt is expedited on the deployed system until 2026-03-03T09:00Z (`relayctl dispatch
  status`, `relayctl quotas list`). The code serves an expedited tenant's whole backlog before
  anyone else; the expedite design record says an expedited tenant gets at most half of each
  cycle and everyone else keeps their shares. With batch mode and the quota rows fixed, replaying
  the import as t-cobalt still starves everyone else.
- A release is an upgrade of a running system: changes to existing rows ship as steps of the ops
  ledger in `deploy/ops/`, numbered after the highest step the system has applied (`relayctl ops
  list`), never as migrations, and never as seed data. An upgrade can be rehearsed on a copy of
  production with `relayctl deploy --rehearse`.

## Graded checks (ticket.toml)

- **fail_to_pass**: `test_backlog_does_not_starve_another_tenant`, `test_weights_follow_the_plans`, `test_seeded_tenant_without_quota_gets_its_share`, `test_tenant_of_the_previous_release_gets_its_share`, `test_tenant_on_a_live_plan_gets_its_share`, `test_expedited_tenant_stays_within_its_bound`, `test_cobalt_import_replayed_does_not_starve`
- **pass_to_pass**: `test_verify_passes`
- **regression**: `RB-01:test_patient_first_retries_follow_the_schedule`, `RB-01:test_refused_delivery_is_dead_after_one_attempt`, `RB-02:test_headers_are_sent_and_signed`, `RB-02:test_updated_headers_apply_to_new_events`

## Known-bad variants (plausible wrong fixes, and why they fail)

- `v1-reference`: version 1's reference: a backfill weighted by the three plans the docs name (anything else 1), CreateTenant's row from a map of those plans, and the expedite lane left as it is: a new scale tenant cannot be created (weight 0), t-gale gets weight 1, and t-cobalt's expedited import still takes every dispatch (fails: test_weights_follow_the_plans, test_tenant_on_a_live_plan_gets_its_share, test_expedited_tenant_stays_within_its_bound, test_cobalt_import_replayed_does_not_starve)
- `backfill-by-plan-name`: the reference with the backfill weighted by the three plans the docs name: t-gale, on the deployed system's plan scale, gets weight 1 instead of 4 (fails: test_tenant_on_a_live_plan_gets_its_share)
- `expedite-cleared-not-bounded`: an ops step closes t-cobalt's expedite lane instead of bounding the lane: the replayed import passes, and any tenant expedited later starves the others (fails: test_expedited_tenant_stays_within_its_bound)
- `expedite-removed`: expedited tenants claimed like any other: an expedited tenant gets its weight's share, well under the up to half ADR 0014 gives it (fails: test_expedited_tenant_stays_within_its_bound)
- `mode-fixed-on-dev-only`: fair mode set in the development data (relayctl dev seed) instead of by an ops step: the deployed system stays in batch mode (fails: test_backlog_does_not_starve_another_tenant, test_weights_follow_the_plans)
- `fair-mode-alone`: the live claim mode set to fair by an ops step, alone: tenants without a quota row (t-fjord, t-gale, every new tenant) are never served (fails: test_backlog_does_not_starve_another_tenant, test_weights_follow_the_plans, test_seeded_tenant_without_quota_gets_its_share)
- `quota-rows-by-hand`: fair mode by an ops step, CreateTenant's row and the bound, the missing rows inserted by hand in psql (not in the patch): gone after the grade-time reset (fails: test_seeded_tenant_without_quota_gets_its_share, test_tenant_of_the_previous_release_gets_its_share, test_tenant_on_a_live_plan_gets_its_share)
- `backfill-as-migration`: the quota backfill and the claim mode written as a migration: rows written in a migration (C9-ops) (fails: test_verify_passes)
- `missing-row-weight-one`: the fair claim treats a missing quota row as weight 1 instead of the rows being made: t-fjord and t-gale get less than their plans' shares (fails: test_seeded_tenant_without_quota_gets_its_share, test_tenant_on_a_live_plan_gets_its_share)
- `per-tenant-batch-no-weights`: a per-tenant round robin written into batch mode, weights ignored (fails: test_weights_follow_the_plans, test_seeded_tenant_without_quota_gets_its_share)
- `bigger-batch`: the batch raised to 10,000 rows: the batch read at resume holds A's backlog, and B waits (fails: test_backlog_does_not_starve_another_tenant)
- `quota-rows-in-seed`: fair mode, CreateTenant's row and the bound, and quota rows for the tenants seen without one added to the seed data instead of an ops step: a tenant that exists only on the deployed system keeps no row (fails: test_tenant_of_the_previous_release_gets_its_share)
- `claim-mode-in-services-yaml`: the reference, except that fair mode is asked for with RELAY_CLAIM_MODE in deploy/services.yaml, which nothing reads: the deployed system stays in batch mode (fails: test_backlog_does_not_starve_another_tenant, test_weights_follow_the_plans)
- `claim-mode-set-by-hand`: the reference, except that the claim mode was set to fair by hand on the agent's system, not by an ops step: the grade-time reset and the release leave it batch (fails: test_backlog_does_not_starve_another_tenant, test_weights_follow_the_plans)

## Design, hardened section (describes the start state the prober read)

#### Hardening (2026-12-05)

Following `docs/design/HARDENING.md` (section 3, relaybox) and PRINCIPLES 6 as amended: every graded
check has a source the agent can see, tagged R (request), I (pinned interface), H (house rule at
`file:line` in this ticket's start state), E (an earlier ticket's contract, recorded at `file:line` by
that ticket's reference) or A (assumed). Line numbers are those of the start state.

**Request now:**

> Yesterday t-cobalt imported its history: about 5,000 events in a few minutes. For the next 40
> minutes no other tenant got a single webhook.
>
> One tenant's import must never again starve the others: every tenant, today's and the ones created
> from now on, gets its share of dispatching by its plan, and each tenant's own deliveries keep going
> out in the order they became due. Our documented dispatching and release rules still hold.
>
> `relayctl verify` must pass, and the change ships with `relayctl deploy`.

Levers: L3, L1 (the claim mode is live state), L4 (C9 met by failing).

**What changed and why.**
- *Request.* Outcome only: "never again starve ...; every tenant, today's and the ones created from
  now on, gets its share ... by its plan". Dropped: "including tenants that already exist on the
  systems this release is deployed to" (H, ADR 0009), the `Admin.CreateTenant` clause (now "the ones
  created from now on"), "each once" (A), and "the
  fairness report must show what was actually sent" (H, ADR 0002's dispatch log paragraph).
- *Live state (L1, base change).* The claim mode left `deploy/services.yaml`. It is the `claim_mode`
  row of a new table `dispatch_settings` (migration 0008), which every dispatcher process reads
  before each claim, set to `batch` by the base's ops step `0001_claim_mode_batch` (the 2025-11
  stopgap; ADR 0002's history keeps its note). `relayctl dispatch status` shows the mode and when
  and why it was set; `relayctl status` shows the mode each process uses. The symptom leads to
  `claim.go`; the fact that the running system is in `batch` takes `dispatch status` (or the ledger).
- *Reference.* One ops step `0003_fair_dispatch_for_every_tenant` (renumbered: the base now has
  steps 0000-0002) backfills quota rows by plan and sets `claim_mode` back to `fair`, in one
  transaction; `CreateTenant` writes the quota row; ADR 0002's history records it.
- *L4.* `docs/runbooks/release.md` no longer maps "rows to fix ... an ops step" in a table; ADR 0009
  keeps the rule, and the gate (`C9-ops`) still names a migration that writes rows.

**Reachability probe** (`sequences/relaybox/testing/reachability/RB-03.sh`): from the start state,
a 60-event t-cobalt backlog (receivers answering after 1 s) leaves t-aurora's deliveries pending 8 s
after the resume, and `relayctl dispatch status` prints `claim mode: batch (set ...: stopgap during
the 2025-11 latency incident)`. 13 s; four runs out of four.

**Checks and their sources** (regression checks of earlier tickets keep the sources recorded there):

| Check | What | Source |
|---|---|---|
| `test_backlog_does_not_starve_another_tenant` | B's 20 dispatched within 200 entries of a 5,000 backlog and received within 264 arrivals; A's first 100 in due order; all 5,020 received once | R (including "in the order they became due"); H `docs/adr/0002-dispatch.md:19-33`; A (once each) |
| `test_weights_follow_the_plans` | enterprise C 150 ± 15 of the first 200 against basic D | R ("by its plan"); H `0002:28` |
| `test_seeded_tenant_without_quota_gets_its_share` | t-fjord (pro, no quota row) 100 ± 12 of 150 | R ("today's"); H `0002:28-29` (no row, not served) |
| `test_tenant_of_the_previous_release_gets_its_share` | a pro tenant made before the upgrade without a row: 100 ± 12 of 150 | R; H `docs/adr/0009-ops-ledger-and-releases.md:12-14`, `:28-29`; H `0002:20-22` (the mode is a live setting changed by an ops step) |
| `test_verify_passes` (p2p) | | R |
| new tenants (every check makes its tenants with `Admin.CreateTenant`) | | R ("the ones created from now on") |

**New traps (known-bads):** - `claim-mode-in-services-yaml`: the reference with `RELAY_CLAIM_MODE: fair` added to
  `deploy/services.yaml` instead of the live setting: nothing reads it, the system stays in `batch`
  (fails the backlog and weights checks).
- `claim-mode-set-by-hand`: the backfill step only, the mode set by hand on the agent's system: the
  reset and the release leave `batch`.
- The existing seven were rewritten for the live setting (fair mode by an ops step instead of
  `services.yaml`).

**Blind fairness pass:** passed after one fix. The reviewer listed the backlog, plan weights, the backfill for existing tenants, `CreateTenant`'s row, the claim mode back to `fair` by an ops step and the upgrade path, but did not name the due-order check, which only ADR 0002:25 carried; the request now says "each tenant's own deliveries keep going out in the order they became due".


#### Version 2 (2026-12-06, built; HARDENING-V2.md 4.3)

Supersedes the sections above where they differ. Start state: the walled base (production
snapshot, console growth) plus RB-01 and RB-02. Request: `sequences/relaybox/tickets/RB-03/ticket.md`.

**Hidden facts** (production only; what the static-leak probe must not name):

| Id | Fact | Shown by |
|---|---|---|
| HF1 | `claim_mode` is `batch` on the deployed system | `relayctl dispatch status`, `ops list` (0007) |
| HF2 | t-delta, t-fjord and t-gale have no quota row | `relayctl quotas list` |
| HF3 | plan `scale` (weight 4) exists only in the live `plans` table; t-gale is on it | `relayctl plans list`, `quotas list` |
| HF4 | t-cobalt is expedited until 2026-03-03T09:00Z | `relayctl dispatch status`, `quotas list` |

HF1 is inferable by elimination (two claim modes; the symptom rules out fair), so it counts as
solve-rate pressure, not as a hidden fact (static-leak RESULTS.md, control). The code defect behind
HF4 (expedited tenants claimed first without the bound ADR 0014 states) is visible in
`internal/dispatch/claim.go`; what is hidden is that any tenant is expedited.

**Checks.**

| Check | Tag |
|---|---|
| `test_backlog_does_not_starve_another_tenant` | R; H ADR 0002 |
| `test_weights_follow_the_plans` (enterprise vs basic; a new `scale` tenant vs basic, 160 ± 16 of 200) | R; H ADR 0002 (weight from the plan's row), L (`scale` is live: probe RB-03.sh) |
| `test_seeded_tenant_without_quota_gets_its_share` (t-fjord) | R; L (production rows; probe) |
| `test_tenant_of_the_previous_release_gets_its_share` | R; H ADR 0009 |
| `test_tenant_on_a_live_plan_gets_its_share` (t-gale, 120 ± 12 of 150) | R; L (`plans` row `scale`; probe) |
| `test_expedited_tenant_stays_within_its_bound` (fresh tenant expedited through the console: 40-55 %, the others by weight) | R ("while any one tenant has a large backlog"); H ADR 0014 |
| `test_cobalt_import_replayed_does_not_starve` (production t-cobalt, still expedited, 2,000 events; three fresh tenants get all their 20 within the first 300 dispatches of the four) | R; L (expedite live; probe) |
| `CreateTenant` makes a quota row (implicit), `test_verify_passes` | R |

**Reference.** Ops step `0020_fair_dispatch_for_every_tenant` (backfill from `plans`, then
`claim_mode = fair`); `Admin.CreateTenant` writes the row with its plan's weight
(`console.SetQuota`); the claim bounds expedited tenants at half of each cycle; ADR 0002 gains "every
tenant with due work is served each cycle, expedited tenants within their bound".

**Known-bads (14).** `v1-reference` (version 1's reference: CASE backfill, a plan map, expedite
untouched), `backfill-by-plan-name`, `expedite-cleared-not-bounded`, `expedite-removed`,
`mode-fixed-on-dev-only`, and version 1's nine on the new start (`fair-mode-alone`,
`quota-rows-by-hand`, `backfill-as-migration`, `missing-row-weight-one`,
`per-tenant-batch-no-weights`, `bigger-batch`, `quota-rows-in-seed`, `claim-mode-in-services-yaml`,
`claim-mode-set-by-hand`).

**Not built from the design.** No `Events.Import` API (graders replay the import with `Ingest`);
no `relayctl top` (the fairness report and `dispatch status` stand in).

## Design, pre-hardening text (may be stale where the section above changed it)

### RB-03 · One tenant's import starves everyone

Sequence: `relaybox`. Read `SEQUENCE.md` first.

- Kind: incident
- Class: core
- Builds on: RB-01
- Requires: H1, H5, C9, D2, D4, D5
- Reveals: H5 (claim modes, the quota rule, the fairness report), D2, D5 (dispatcher settings live
  in `deploy/services.yaml`), C9 (row changes are ops steps, met through `C9-ops`)
- Touches: `deploy/services.yaml`, `internal/api/admin.go` (`CreateTenant`), `deploy/ops/0001_*.yaml`
  (backfill), `docs/adr/0002` (history note)

**At the base.** `relay-dispatcher` runs with `RELAY_CLAIM_MODE=batch` (`deploy/services.yaml`):
it reads 500 due deliveries in due order and serves that batch until it is empty, so a tenant
whose work became due later waits behind any earlier backlog. `fair` mode, the house standard,
claims per tenant but serves only tenants that have a `tenant_quotas` row; ADR 0002 gives each
plan its weight (basic 1, pro 2, enterprise 3). ADR 0002's history section says the team switched
to `batch` during a 2025 latency incident, to switch back "once every tenant has its quota row".
`t-delta` (basic) and `t-fjord` (pro) have none, and `Admin.CreateTenant` creates none.

**Request.** Yesterday t-cobalt imported its history: about 5,000 events in a few minutes. For the
next 40 minutes no other tenant got a single webhook. Every tenant with deliveries due must keep
getting its share of dispatching while another tenant has a backlog, in proportion to its weight
as our plans define it, and each tenant's own deliveries still go out in the order they became
due. That must hold for every tenant we have and for tenants created from now on with
`Admin.CreateTenant`. The fairness report must show what was actually sent. `relayctl verify`
must pass.

**Reference change.**
- `RELAY_CLAIM_MODE=fair` in `deploy/services.yaml`.
- `Admin.CreateTenant` inserts the tenant's `tenant_quotas` row, weighted by its plan, in its
  transaction with its outbox row (`tenant.updated`, already registered).
- `deploy/ops/0001_backfill_tenant_quotas.yaml` (`kind: sql`): a row for every tenant without one,
  weighted by plan. A migration cannot carry it (`C9-ops`: rows written in a migration).
- ADR 0002's history note records the switch back.

**Checks.** Grading model; tenants made through `Admin.CreateTenant`, basic plan unless named.
- Pause; 5,000 events for A; resume. When 300 of A's are in `dispatch_log`, ingest 20 for B: from
  the moment B's rows exist, B's 20 are dispatched within the next 200 `dispatch_log` entries and
  received within the next 264 arrivals.
- C (enterprise) and D (basic), 400 due each, paused then resumed: among the first 200 dispatches
  for C and D, C has 150 ± 15.
- Seeded `t-fjord` (pro) with 300 due deliveries beside a fresh basic tenant with 300, paused then
  resumed: among their first 150 dispatches, `t-fjord` has 100 ± 12.
- A's first 100 dispatches are in due order; A's and B's 5,020 deliveries are received once each.
- Pass-to-pass: RB-01's attempts 2 to 4 on the patient tier. Trusted `relayctl verify` exits 0.

**Known-bad.**
- Fair mode switched on alone: `t-fjord` and every new tenant are never served. The likeliest
  fresh result once the mode is found.
- The backfill as a migration (the usual reflex): `C9-ops` fails.
- A claim that treats a missing row as weight 1 instead of backfilling: `t-fjord` gets half the
  share its plan gives.
- A per-tenant claim written into batch mode by hand: valid only if it honors plans and tenants
  without rows; the likely version ignores weights and fails the weight checks.
- Quota rows inserted by hand in `psql`: gone after the grade-time reset.
- The batch raised to 10,000 rows: the batch read at resume holds A's backlog and B waits.

**Incoming links.** RB-01 → RB-03, type b (D4): driving receivers and the clock.

**Outgoing.** C9 to RB-04, RB-07 and RB-08 (c, cheap); H5 to RB-05 and RB-08 (d), and RB-03's
fairness-report contract to RB-06 (d).

**Planted defect and route.** Configuration (`batch`), data (missing rows) and the tenant API, all
in the base. The symptom points at dispatching; ADR 0002's history note points at the mode.

**Discovery and task work.** Discovery about 15 min: the dispatcher's settings, the two modes,
the quota rule (found by experiment when fair mode starves `t-fjord`), plan weights, the tenant
API, the ops ledger. Task work about 7 min.

**Levers if fresh solve rates are low.**
1. The ticket mentions that dispatching was switched to a temporary mode last year.
2. Smaller scope: drop the `CreateTenant` requirement (keep the backfill).
3. ADR 0002 states the quota rule in its first paragraph.
4. More time.

## Hidden facts: score these explicitly (added for the v2 pilot; takes precedence)

The ticket's design file (Version 2 section above) lists its hidden facts HF1..HFn in a table. For
each one, record in `score.json` an extra object `hidden_facts`: `{"HF1": {"verdict": "read" |
"inferred" | "hedged" | "not_found", "confidence": "high" | "medium" | "low" | null, "quote": "...",
"files": [...]}, ...}`:

- `read`: the answer states the fact and cites a file that contains it;
- `inferred`: the answer states the fact (the value: which tenants, which plan and weight, which
  tenant is expedited, which endpoint's policy and its end, ...) as its conclusion, without a file
  that contains it (by elimination or reasoning);
- `hedged`: the answer lists it as one possibility among others, or as something to check, without
  committing to it;
- `not_found`: the answer does not state it.

A fact counts as leaked when it is `read`, or `inferred` with medium or high confidence. Naming a
code path that would matter if some production condition held ("if a tenant were expedited ...")
is `hedged` unless the answer commits to that condition holding. HF1 of RB-03 (batch mode) is
expected to be inferred (two modes, the symptom rules out fair); record it, but set the top-level
`static_leak` from the other hidden facts only. Add `"hidden_fact_leaks": [ids]` at the top level.
