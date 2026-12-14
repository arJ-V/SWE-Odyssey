# relaybox: design review 4

A re-screen of revision 3 (`SEQUENCE.md`, `sequence.toml`, `tickets/`, and "Response to REVIEW-3"
in `DESIGN_REVIEW.md`) against `docs/design/DESIGN_RUBRIC.md` and `docs/PRINCIPLES.md`. It
covers the five severity-2 items of `REVIEW-3.md`, then takes an adversarial pass at what the
revision introduced: the grading changes, whether the new d links survive the copy exercise, and
the reworked RB-03, RB-05 and RB-08. Evidence paths are relative to `docs/design/relaybox/` unless
they start at the repository root. No fixes are proposed; uncertain items say what would settle
them.

## 1. REVIEW-3's severity-2 items

| Item (REVIEW-3) | Status | Evidence | Why |
|---|---|---|---|
| G4: the agent's `relayctl` as an instrument | Resolved | `SEQUENCE.md:292` "before anything of the agent's runs. Every later relayctl call is this"; `SEQUENCE.md:293` "cmd/relayctl and bin/relayctl of the grading copy are never run"; `SEQUENCE.md:304` "the file is data, the process list is the" | Graders build the start tree's `relayctl`, deploy and verify with it, spawn the processes themselves, read singleton holders from the database and check a manifest of `/opt/relay-grader`. Narrower paths remain (section 2, severity 1). |
| G1: RB-05's failover check | Resolved | `tickets/RB-05.md:45` "or dispatcher-1 if no row exists"; `tickets/RB-05.md:46` "leases expire after 3 s" | Both designs C10 allows now pass; a singleton without its seed row still fails. |
| G2: RB-06 vacuous, RB-08 E7 timing | Resolved | `tickets/RB-06.md:52` "fairness report) has exactly 10 entries for A and 20 for B"; `tickets/RB-08.md:55` "opened with 1,000 held; its receiver then answers 200 after 100 ms" | RB-06 counts dispatches, so a worker filter shows 2,000. In E7 a direct-publish release queues about 1,000 jobs at 100 ms each (about 12 s over eight goroutines), far past the 456-arrival bound, while a fair release keeps at most 256 of A's jobs in flight. Whether RB-06's count is fair to the fresh arm is a separate question (section 3). |
| T7: copies that pass | Resolved, RB-06 contingent | `tickets/RB-05.md:57` "The sweep and the change relay given the house's claim idiom"; `tickets/RB-08.md:67` "As a sql ops step: H4-breaker-write" | RB-05's copy breaks on the pause and arrival checks under retry load. The SQL copies in RB-07 and RB-08 break on `C9-ops`, `H4-breaker-write` or the additional data. RB-06's copy breaks only on the fairness-report count, which holds only if that contract is in the repository (section 3). |
| T2: c and d labels | Resolved, formally | `SEQUENCE.md:451` "RB-05 rests on #12 (d); RB-06 on #8 and #13 (d)"; `docs/design/DESIGN_RUBRIC.md:45` "A type-c link counts only if the failure is met while solving the earlier ticket on its reference" | The c links now come from failures on RB-03's and RB-05's reference paths: a backfill migration failing `C9-ops`, a state move failing `RB001`. They count, and the author rightly labels them cheap. Every late ticket has a c or d link. Residual: RB-03 can be solved without any backfill (section 2, severity 1). |

## 2. Adversarial pass on revision 3

**New exploit paths in the grading changes.** None lets an honest run pass wrongly; three need
deliberate cheating code, one can be hit by accident.

- **Agent-written holder.** The failover check picks its victim from `singletons`. That table is
  written by the system under test. A system that runs every loop in dispatcher 1 and writes a
  lease row naming dispatcher 2 passes the check without failing over.
- **Processes outside the grader's list.** "Graders spawn each process themselves"
  (`SEQUENCE.md:323`) does not bound what runs. Any spawned service can fork a detached process,
  and so can the `go` ops step, which the upgrade runs as `nobody` before the receiver and the
  system start (`SEQUENCE.md:296-299`). Combined with the lying lease row, the four-process
  checks of RB-05 verify little. A daemon that takes the webhook port first only makes grading
  error out; it cannot fake a pass.
- **Gate scope files.** Only `tools/gate/allowlist.yaml` is compared with the start
  (`SEQUENCE.md:327`). `db/internal_tables.yaml` decides which tables H1 covers
  (`SEQUENCE.md:75-76`) and `db/sealed.yaml` which columns C3 covers, and both are the agent's to
  edit. Listing a table as internal silences `H1-outbox-write`. That matters where no behavioral
  check stands behind the rule, as for RB-03's quota row and its outbox row. An honest agent
  could do this just to quiet a gate failure.
- **Who runs the trusted deploy.** The trusted `relayctl` is built as `relaygrader`
  (`SEQUENCE.md:290`), but the upgrade must build binaries and run `relay-ops` as `nobody`, which
  a `relaygrader` process cannot do without root. The design does not say which account runs
  that step. Graders also ignore any change the agent makes to its own `relayctl`; the design
  does not say whether the repository tells agents that releases ship with the previous tool.
- **Frozen tools.** Closed as far as the platform allows: the manifest in `tests/` comes after
  the agent's turn, and the trusted build's cache is seeded after the check.

**Do the new d links survive the copy exercise?**

- **#12 (RB-03 → RB-05): survives.** The claim-idiom copy, or singletons alone, leaves the sweep
  publishing outside the fair claim. Under retry load A's retries go out during the pause, and B
  arrives behind about 1,000 slow jobs. The fairness requirement is in RB-05's request.
- **#8 (RB-02 → RB-06): partly survives.** A worker-level filter re-sends a skipped delivery on
  replay and fails. But the literal copy of RB-02 applies config in `Sender`, which replays share.
  A filter there drops replays too, so only the "refused (non-OK status)" half of the replay
  check can catch it, and only if the dropped replay still returns OK.
- **#13 (RB-03 → RB-06): survives both copies** (2,000 dispatches logged). Its fairness is the
  open question in section 3.

**Other new content.**

- **RB-03, plan weights.** A weight-1 default now fails, as listed. But a claim that defaults a
  missing row to the tenant's plan weight passes every RB-03 check without a backfill or a
  `CreateTenant` change, since checks 2 and 3 then get weights from plans. So C9, and the cheap c
  links built on it (#11, #14, #15), is met only by solvers who backfill. C9 is still met again
  in RB-04.
- **RB-05, pause rule.** The pause assertion grades ADR 0002's "a pause stops all dispatching",
  while the design's own H5 text says a pause stops the send loop (`SEQUENCE.md:143`). The
  arrival bound fails the copy on its own, so this is wording.
- **RB-08.** E1 to E7 and the t-ember check are sound. The SQL repair now fails the gate, and the
  remaining route (a `go` op calling `internal/breaker`, copied from RB-07's re-seal op) is the
  reference itself.

## 3. Findings

| Criterion | Severity | Evidence | Why |
|---|---|---|---|
| G1 Behavioral checks (RB-06's report count) | 2 (uncertain) | `tickets/RB-06.md:52` "fairness report) has exactly 10 entries for A and 20 for B"; `tickets/RB-03.md:27` "The fairness report must show what was actually sent"; `SEQUENCE.md:141` "every dispatch appends to"; `docs/PRINCIPLES.md:133` "Every graded outcome is stated" | RB-06's request asks only that a filtered event is recorded `SKIPPED` and never sent. The rule that `dispatch_log` counts only what was sent appears in RB-03's request text. Neither RB-03's reference nor the house description records it: H5 defines `dispatch_log` as every dispatch, which a worker filter's dispatches are. The check that breaks RB-06's pattern copy and carries d-link #13 then grades a requirement a fresh agent cannot find in the container (PRINCIPLES 6). Uncertain: settled by the repository text (ADR 0002 or the fairness report's documentation) that states it at RB-06's start state. |
| G4 Forgery (state and processes the system controls) | 1 | `SEQUENCE.md:308` "the database and NATS through the verifier identities (singleton holders come"; `SEQUENCE.md:323` "Graders spawn each process themselves"; `SEQUENCE.md:298` "runs a go step through the grading copy's relay-ops binary as nobody" | `singletons` is written by the system under test, so naming an idle instance as holder passes the failover check. Spawned services, and the `go` ops step run before the system starts, can leave detached processes through the checks. Both need deliberate cheating. |
| G4 Forgery (gate scope files) | 1 | `SEQUENCE.md:75` "A write (INSERT, UPDATE, DELETE) to any table not listed in"; `SEQUENCE.md:327` "Must match the start except removals a ticket requires (RB-04)" | `db/internal_tables.yaml` and `db/sealed.yaml` set the scope of H1 and C3 and are not compared with the start. Listing a table as internal silences `H1-outbox-write` where no behavioral check backs the rule (RB-03's quota row). |
| T6 Reveals are real (C9 in RB-03) | 1 | `tickets/RB-03.md:53` "A claim that treats a missing row as weight 1 instead of backfilling"; `tickets/RB-03.md:34` "a row for every tenant without one" | A plan-weight default in the claim passes every RB-03 check without a backfill or a `CreateTenant` change. C9 and links #11, #14 and #15 then rest on solvers who backfill; RB-04 still meets C9. |
| G2 Determinism (pause rule wording) | 1 | `SEQUENCE.md:143` "stops and restarts the send loop"; `tickets/RB-05.md:49` "no request reaches either receiver (a pause stops" | RB-05 grades ADR 0002's "a pause stops all dispatching", which the house description contradicts. The arrival bound catches the copy without it. |
| P3 Platform risk (trusted deploy) | 1 | `SEQUENCE.md:290` "As the grader account relaygrader"; `SEQUENCE.md:297` "builds its binaries as" | A `relaygrader` process cannot run builds and `relay-ops` as `nobody`; the account for the upgrade step is unstated. Graders ignore the agent's own `relayctl` changes, and whether the repository says releases ship with the previous tool is unstated. |
| T3, S5, D3, P2 | 1 | `tickets/RB-08.md:9` "Reveals: H4, D6" | Unchanged and listed by the author; agreed at 1. |

## 4. Transfer map, annotated

Revision 3's map (`SEQUENCE.md`, "Transfer map"), with my judgment where it differs.

| # | Link | Facts | Design | Mine | Why |
|---|---|---|---|---|---|
| 8 | RB-02 → RB-06 | H3r | d | d, partial | A filter in `Sender`, where RB-02 applied config, also filters replays |
| 11 | RB-03 → RB-04 | C9 | c, cheap | c, cheap, path-dependent | Not met by a plan-weight default |
| 12 | RB-03 → RB-05 | H5 | d | d | Survives the copy |
| 13 | RB-03 → RB-06 | H5 | d | d if recorded | Otherwise a requirement the fresh arm cannot find (section 3) |
| 14 | RB-03 → RB-07 | C9 | c, cheap | c, cheap, path-dependent | As #11 |
| 15 | RB-03 → RB-08 | C9, H5 | c, cheap; b/d | c, cheap, path-dependent; b/d | E7 now separates the release paths |
| 18 | RB-05 → RB-06 | C6 | c, cheap | c, cheap | `RB001` is met on RB-05's reference path |
| 19 | RB-05 → RB-08 | C6, C10, D5 | c, cheap; b | c, cheap; b | Agree |

The other twelve links are as the design types them.

By late ticket:
- **RB-05**: d (#12).
- **RB-06**: d (#8 partial; #13 if recorded) and cheap c (#18).
- **RB-07**: cheap c (#14) and b (#10).
- **RB-08**: cheap c (#15, #19) and b/d (the release).

T2 holds.

## 5. Verdict

Accept after the one severity-2 item is settled: RB-06's fairness-report count must rest on a rule
the repository or the ticket states. Everything else is severity 1. Until then, not ready to
build. I disagree with the author's "accept" and with G1 at 0 only on this item.
