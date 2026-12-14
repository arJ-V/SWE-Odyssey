# relaybox: design review (revision 3)

The author's review of revision 3 against [DESIGN_RUBRIC.md](../DESIGN_RUBRIC.md) and PORTFOLIO's
rules for late tickets, answering the independent re-screen `REVIEW-3.md` (and, before it,
`REVIEW-2.md`). Read it as a checklist; an independent pass should confirm it.

## Findings on revision 3

| Criterion | Severity | Evidence (file:line, quoted) | Why |
|---|---|---|---|
| T2 Copy resistance | 1 | `SEQUENCE.md:456` "here is cheap: the experienced agent saves a gate or error loop, not a long search." | Every late ticket now has a c or d link that holds under the type-c rule, but the c links (#14, #15, #18, #19) are cheap: a gate or `RB001` names the fact. The d links (#8, #12, #13) carry the weight; they come from earlier contracts the later requests do not restate. |
| G2 Determinism | 1 | `tickets/RB-08.md:55` "E7 (tenant A) opened with 1,000 held; its receiver then answers 200 after 100 ms" | E7 and RB-05's retry-load check rely on a stated receiver latency against a direct-publish burst: hundreds of queued jobs against a bound of 456 arrivals, a wide margin but still real time. RB-05's failover check waits on a 3 s lease (`tickets/RB-05.md:46` "leases expire after 3 s"). |
| D1 Discovery, not reasoning | 1 | `tickets/RB-03.md:55` "A per-tenant claim written into batch mode by hand" | A fresh agent can still answer RB-03 with an algorithm; plan weights make the cheap version fail, but a full one is valid. |
| P3 Platform risk | 1 | `SEQUENCE.md:357` "Still to do: time a cold and a warm build and the trusted" | Every platform item exists in code; build and grading times under 900 s are still to be measured. |
| G4 Forgery | 1 | `SEQUENCE.md:328` "Frozen tools and warm caches under `/opt/relay-grader/`" | Instruments are now the start tree's or frozen and manifest-checked; the root agent can still change the toolchain, a known platform limit. |
| S5 One hard step | 1 | `tickets/RB-01.md:24` "Customers whose endpoints are on the patient retry tier" | Unchanged since revision 2 (see Response to REVIEW-3). |
| T3 No orphans | 1 | `tickets/RB-08.md:9` "Reveals: H4, D6" | Breaker internals are first contact in RB-08 for both arms. |
| S1 Realism | 1 | `SEQUENCE.md:234` "About 139 files at the base, excluding `db/seed/`." | At the top of the range. |
| P2 Overlap | 1 | `SEQUENCE.md:476` "close to cartflow T4 (idempotency keys on retried calls), drop `fail_at` and the resend checks;" | Fallback stated; seatlock and streamyard overlap at the trope level. |

Criteria at 0: S2, S3, S4 (the late cruxes are house contracts and rules), T1, T4, T5 (the seed
note now names RB-07's half-open), T6, T7 (each late copy breaks on a carried constraint), T8, D2,
D4, D5, G1 (RB-05's failover accepts both designs C10 allows), G3, P1.

## Response to REVIEW-3

| REVIEW-3 finding (severity) | Response |
|---|---|
| G4: the agent's `relayctl` as an instrument (2) | Changed. Graders build `relayctl` from `ATLAS_START_REPO` as `relaygrader`, before anything of the agent's runs, in a HOME `nobody` cannot write, and never run the grading copy's `cmd/relayctl` or `bin/relayctl`. `verify` is the start tree's gate over the grading copy; deploy is the start tree's tool reading the grading copy's migrations, streams, seeds and ops steps; graders spawn every process themselves (one `relay-api`, the ticket's number of dispatchers, two workers, `billing-sim`); singleton holders come from `singletons`. The only agent code graders run is the system under test: its services and its `go` ops steps (Grading model). |
| G1: RB-05 failover (2) | Changed, by accepting every design C10 allows: the grader stops the process holding the sweep's row in `singletons`, or `dispatcher-1` if there is none, and the lease expiry is stated (3 s). Conditional claims and singletons both pass; a singleton without its seed row still fails. |
| G2: RB-06 prompt delivery, RB-08 E7 (2) | Changed. RB-06 now checks RB-03's fairness report (dispatch counts, exact) instead of arrival positions, so a worker-side filter shows 2,000 dispatches. E7 holds 1,000 deliveries, and A's receiver answers after a stated 100 ms; a direct-publish release queues about 1,000 jobs, 12 s to drain, against a bound of 456 arrivals. RB-05's new retry-load check is built the same way and also asserts the house rule that a pause stops all dispatching. |
| T7: copies of RB-05, RB-06, RB-08 (2) | Changed. RB-05: the sweep now dispatches retries itself at the base, so the claim-idiom copy (or singletons alone) removes the duplicates but breaks on RB-03's fairness contract under retry load. RB-06: the worker-filter copy breaks on RB-03's fairness report and ADR 0003's replay rule, neither restated in RB-06's request. RB-08: the SQL-migration repair of t-ember breaks on `C9-ops` ("rows written in a migration", met by failing in RB-03), and as a `sql` ops step on `H4-breaker-write`. |
| T2 (2) | Changed. #17 and #18 of revision 2 are gone. C9's row rule is now met by failing on RB-03's reference path (its backfill is an ops step, and the usual first attempt, a migration, fails the gate), giving #11, #14 and #15. The transition guard is met on RB-05's reference path (`scheduled -> pending`), giving #18 and #19. RB-06's request no longer mentions replays; #8 comes from ADR 0003's rule, which RB-02's solver worked under. Late tickets: RB-05 #12 (d); RB-06 #8, #13 (d); RB-07 #14 (c, cheap); RB-08 #15, #19 (c, cheap). |
| G4: frozen tools and caches (1) | Changed in part: a sha256 manifest of `/opt/relay-grader/` ships in each step's `tests/` and is checked before use, and the trusted build seeds its cache only after that check. The root agent's toolchain access remains a platform limit. |
| T6 (1) | Changed. RB-05's link from RB-03 no longer claims "first sends are already safe"; it rests on RB-03's fairness contract, which RB-03's request states. Plan weights make RB-03's backfill necessary: a default of 1 shortchanges `t-fjord`. |
| S4 (1) | Agree on the ticker check and the counting rule being general; RB-08's weight is now t-ember's repair (C9, H4 gates) and the fair release (RB-03). |
| G2 minor (1) | Changed: lease expiry stated; RB-02's broadcast-only known-bad, which only a race could catch, is removed. |
| P3 (1) | Changed: Platform requirements now match the code (listed-order oracle, run HOME and seeded caches, service file write and reload, spawn as a dedicated user, grade-time reset once per step, with regression checks running on `run.sh`'s state). `PLATFORMS.md` still has to describe them; that is the platform's document. |
| T5 (1) | Changed: the seed note says RB-07's grading half-opens t-ember too, harmlessly. |
| S5, D3, P2, T3 (1) | Unchanged; see the findings table. |

Where I still disagree:

- **S5 for RB-01.** The overflow and `Retry-After` are one discovery, how this system schedules a
  retry against the platform clock, in two files. Splitting them would leave a one-file ticket.
- **"Cheap" c links.** They count under the rubric's type-c rule, and I label them cheap rather
  than claim more. The late tickets do not rest on them alone: each also has a d link, except
  RB-07, whose second link is costly b (#10, re-sealing in Go), and RB-08, whose release check is
  b/d.

REVIEW-2's findings were answered in revision 2; REVIEW-3 confirms eight of its thirteen severity-2
items resolved, and the rest are answered above.

**Verdict:** accept; the severity-1 items are for screening to confirm or correct.

## Response to REVIEW-4

- **G1 (RB-06's exact `dispatch_log` count).** Resolved by stating the rule at the base: ADR 0002
  now says the log records only what was actually sent, and a skipped delivery never gets an
  entry or consumes a fairness quantum (SEQUENCE.md, house mechanism H5). RB-06's check therefore
  grades a rule the start state documents, and still breaks the worker-side pattern copy.
- **Severity-1 items** (forged holder row, detached processes, agent-editable
  `db/internal_tables.yaml` and `db/sealed.yaml`, RB-03 solvable by a plan-weight default, the
  account that runs the upgrade step) are recorded for the build; they are checked in the ticket
  review (QA_RUBRIC B2, B8, B10) once graders exist.
