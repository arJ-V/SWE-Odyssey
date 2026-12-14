# pgshift: design review (revision 3)

The designer's own review of revision 3 of `docs/design/pgshift/` against
[DESIGN_RUBRIC.md](../DESIGN_RUBRIC.md) and PORTFOLIO's rules for late tickets, answering the
independent review `REVIEW-3.md`. It applies REVIEW-3's two rules for transfer: a type-c link
counts only if its failure is met on the earlier ticket's reference path; a c or d link carries
nothing when a valid later solution can skip the carried fact, when the later start state shows it
in code the solver must open anyway, or when an earlier request stated it. Being findable does not
make a link c or d; having to fail first, or to combine contracts no single read shows, does. It
also applies PLATFORMS' amended rule that the verifier never runs the builder's code inside the
database: writes and reads of builder-owned data go through non-superuser connections, a relation
is asserted to be a table before it is read, and rows the grader wrote are read back. REVIEW-2's
items are tracked in REVIEW-3's section 1; what REVIEW-3 found open is answered below. Citations are
relative to `docs/design/pgshift/` and were checked with
`uv run python scripts/qa/check_evidence.py docs/design/pgshift/DESIGN_REVIEW.md --root docs/design/pgshift`.

## Findings on revision 3

Criteria not listed (S1, T1, T3, T4, T5, T6, T7, T8, D2, D4, D5, G1, G3, P1) were judged severity 0.

| Criterion | Severity | Evidence (file:line, quoted) | Why |
|---|---|---|---|
| T2 Copy resistance | 1, uncertain | SEQUENCE.md:652 "By late ticket: PS-05 rests on #6 (d, cheap to find) with #7 and #8 (b); PS-06 on #9 (d," | Three of the four late tickets keep a link no valid solution skips (#6, #9, #11). Each costs a careful fresh agent general knowledge applied in the right place (session state on a pool, hot-standby conflicts), so the gain is moderate. PS-08 has no c or d and rests on moderate b in sum. The hint test on PS-06 and PS-07 decides. |
| S4 Pretraining test | 1 | SEQUENCE.md:320 "long transactions on a hot standby conflict with replay and get canceled (P12's idea)" | Every late crux has a general half, and the design lists them. What carries is where this system puts them: the policy's pool path and the PDF stamp (PS-05), the replica every GET reads (PS-06), the export as the long reader (PS-07), the previous version's dependence on the triggers (PS-08). |
| S2 House mechanisms | 1 | SEQUENCE.md:136 "there is no gate rule, since it is live state"; SEQUENCE.md:178 "No gate rule: connections are configuration, and graders check them by behavior." | H2 and H4 have no static gate; graders check them by behavior. |
| S3 Facts are this system's | 1, uncertain | SEQUENCE.md:258 "Standby replay and locks."; SEQUENCE.md:703 "Still to run, since they need the base" | BUILD phase 1 probed the facts on the pinned images: P12 and P13 hold as written, and the narrower forms of P2, P3, P5 and P9 are now in the facts table. Still unmeasured, because they need the base: B6, B7, B5's `shiftctl` runs, P8's added column on the base, the exploit trials and the hint probes. |
| S5 One hard step | 1 | tickets/PS-05.md:11 "C6 (the paths that write outside model callbacks), H5's actor plumbing; H4's pools" | PS-05 still joins the pool move, the policy's second path and the writes outside callbacks; each has a lever that drops one part. |
| D1 Discovery, not reasoning | 1 | tickets/PS-08.md:113 "a transaction can tell a trigger who audits it. Task work about 11 min." | PS-08's mark keeps some design reasoning once the facts are found. PS-06's and PS-07's fixes are short once the replica's behavior is understood. |
| D3 Budget | 1 | tickets/PS-08.md:115 "New to the system about 28; knows it about 12."; tickets/PS-05.md:132 "New to the system about 27; knows it about 12." | PS-04, PS-05 and PS-08 at 27 to 28 fresh minutes with a 90 s rehearsal loop. Screening decides; each has levers. |
| G2 Determinism | 1 | SEQUENCE.md:467 "client of the pool connected (builder identity) and waits until SHOW SERVERS lists at least 5" | P3a holds only with idle server connections, and `RECONNECT` empties the pool; with the wait in step 6, every known-bad that depends on P3a failed every time when probed (200 of 200 actors wrong; the `general-recipe` release step lost its timeout 8 of 8 times). Replica pauses follow the LSN rule (P2). |
| G4 Forgery | 1 | SEQUENCE.md:502 "Known platform limit (the agent is root in main)" | Ruby and the grader venv stay the platform floor. Every other tool the grading relies on is the grader's own copy or is checked against a manifest from `tests/`. |
| P3 Platform risk | 1, uncertain | SEQUENCE.md:270 "A grading run under 900 s, two trials in parallel on the 8 CPU box, for PS-05" | PS-05's load, PS-07's two exports under conflicts and a Rails boot per probe release, all unmeasured. |
| P2 Overlap | 1 | tickets/PS-01.md:34 "5 attempts in all, waiting 1, 2, 4 and 8" | PS-01's timed schedule echoes relaybox RB-01 in shape; the doubled release, the other echo, is gone. |

## Response to REVIEW-3

| REVIEW-3 item (severity) | Change | Evidence in revision 3 |
|---|---|---|
| T2, S3, PS-06 (2) | Replaced again. The doubled release left with its premise, so no reference writes that a database lock cannot cover a migration, in ADR 0002 or anywhere else. The new PS-06, "API reads hang during releases": PS-03's reference reads every GET from the replica, where a release's replayed `ACCESS EXCLUSIVE` lock waits behind a long replica read and holds new reads behind it, out of reach of PS-01's primary-side policy (P12, P13). No valid solution skips #9; each contract is one read away, so it is typed d, moderate. Its latent fault is PS-03's routing, which passes PS-03's grader. The transaction-held lock REVIEW-3 describes is kept as a probe only. | tickets/PS-06.md:24 "During Tuesday's release, the one that added orders.priority, GET requests that touch"; tickets/PS-06.md:75 "PS-01, PS-03 → PS-06, type d, moderate (H1a, H4, P12): PS-01's policy guards the primary; PS-03"; SEQUENCE.md:715 "A transaction-level advisory lock held in an open transaction" |
| T2, T7, PS-07 (2) | Replaced. Moving notes left with the ticket, and with it the request that promised audit readers no change. The new PS-07, "Run the month-end export on the replica", is the move PS-05's request announced: the export's one long transaction becomes, on the replica, the reader PS-06's solver watched hold replay back (#11, c). The nearest copies (PS-05's process move, PS-03's reading role) give `url-only`, which the checks fail; resuming after a cancel or pausing replay fail on PS-03's window (#12, d on those routes only). | tickets/PS-07.md:89 "PS-06 → PS-07, type c (P12): PS-06's solver reproduced the stall: a long read on the replica held"; tickets/PS-07.md:61 "url-only: the export moved to the reading role (or its primary URL pointed at the replica), its"; tickets/PS-07.md:71 "resume-after-cancel: one long transaction, resumed from the next customer after each cancel: it" |
| G4, the view swap (2) | Changed to the amended rule, as relaybox does it: no superuser in grading; every read of schema `public`, on either host, locks the tables it names and asserts `relkind = 'r'` in one read-only transaction before reading; inputs are written as the builder and read back. Exploit trials added: `view-for-a-table` (`shift_ledger`, then `orders`), `trigger-drops-grader-rows`, `products-copy-hidden`. | SEQUENCE.md:405 "No superuser in grading."; SEQUENCE.md:414 "Reads of the system's tables are checked first."; SEQUENCE.md:508 "view-for-a-table: a migration renames shift_ledger (and, in another trial, orders) and puts a" |
| G4, the grader tag (1) | Changed. No actor value excludes anything: grader writes set none, setup happens before the grader's mark, and PS-08 (and PS-05's actor check) count every event on the changed rows after the mark, whatever its actor. A new version that sets any actor still shows two events per change. | SEQUENCE.md:421 "No tag is trusted."; tickets/PS-08.md:51 "downloads; reprice jobs run on both versions' workers. For each change it notes the highest audit"; tickets/PS-08.md:73 "products-copy-hidden: the same, with the new version setting its actor to a value the grader" |
| G4, B10, the previous version's toolchain (1) | Changed. `shiftprev` runs on a frozen gem copy in `/opt/pgshift-prev/bundle` alone, checked against a manifest shipped in `tests/`, with a bootsnap cache built fresh in its run home; main's gems and the `/opt` seed cache are off its path. | SEQUENCE.md:443 "the builder identity. Its gems come from /opt/pgshift-prev/bundle alone (GEM_HOME, GEM_PATH" |
| T2, PS-05 (1) | Recorded as REVIEW-3 types them: #6 d, cheap to find (no valid solution skips it); #7 b, moderate, d on the per-request-transaction route; #8 b. PS-03's request no longer names the PDF stamp, so most PS-03 solvers meet it by failing; that changes PS-03's difficulty (its lever 1 restores the sentence), not #7's type. | SEQUENCE.md:640 "b, moderate; d on the per-request-transaction route"; tickets/PS-03.md:32 "Everything the API does today keeps working, and a key created a moment ago must work at once." |
| T2, PS-08 (1) | Recorded: #15 b, moderate; #16 b, moderate; #17 a or b, cheap; #18 a and b. No cheap change gives PS-08 a c or d without hiding what PS-04's request and ADR 0003 already say; PS-04's request is unchanged. The hint test measures the sum. | tickets/PS-08.md:104 "No c or d reaches PS-08: it is carried by moderate b across four tickets (the release model, the" |
| G1 (1) | Changed. PS-05's pool bound is sampled only after the previous version has stopped, and the grader leaves out its own direct sessions by the backend ids it recorded. PS-07's promise to audit readers left with the old PS-07. | tickets/PS-05.md:62 "Pools, from the admin console and pg_stat_activity, sampled after the previous version has" |
| G2 (1) | Changed. Probe releases whose checks rely on P3a never overlap a load; PS-06's and PS-07's run under a light read load and rely on nothing in P3a. The P3a probe also runs under the 250-client load. | SEQUENCE.md:463 "Probe releases whose checks rely on P3a (PS-01's lock checks through the" |
| G3 (1) | Gone with the old PS-06: `house-lock-helper` is no longer a known-bad. | tickets/PS-06.md:55 "primary-policy-tightened: the lock policy's timeout lowered on the primary (what shiftctl locks" |
| T4 (1) | Changed. PS-07 repeats PS-05's process move and meets the replica behavior PS-06 exposed; PS-08 meets PS-05's per-transaction context; both were added in between. | SEQUENCE.md:667 "connection) and meets the replica behavior PS-06 exposed, added in between; PS-08 repeats PS-04's" |
| T5, T6 (1) | Changed. ADR 0003 says the pipeline runs one release at a time, so PS-05's reference keeps its request's promise when it turns Rails' lock off on the pool; PS-05 lists P3d and P7 as met only by solvers who do not turn the lock off first. | SEQUENCE.md:156 "The deploy pipeline runs one release at a time (ADR 0003); since PS-05 that is all that keeps two"; tickets/PS-05.md:10 "pool), P3d and P7 (only for solvers who do not turn Rails' lock off from the usual recipe first)," |
| T1 (1) | Changed. PS-06's outgoing link is #11, a c that every valid PS-07 solution needs. | tickets/PS-06.md:85 "P12 to PS-07 (c: a long transaction on the replica holds replay back and is canceled" |
| S4 (1) | Accepted; stands at 1, stated per ticket. | SEQUENCE.md:328 "tooling. P3a is the graders' determinism, not something a solver needs. Each late crux is a general" |
| D4 (1) | Changed. No gate ticket in revision 3: PS-07's fact is documented hot-standby behavior. | SEQUENCE.md:590 "No gate ticket: the nearest candidate, PS-07," |
| D1 (1) | Partly. The lease reasoning left with the old PS-06; PS-08's mark stays (finding above). | tickets/PS-08.md:113 "a transaction can tell a trigger who audits it. Task work about 11 min." |
| D3, D5 (1) | D5 changed: PS-06 22 against 11 minutes (2.0), PS-07 25 against 12 (2.1), following moderate links. D3 stands (finding above). | SEQUENCE.md:598 "discovery share: PS-04 is mostly task work (many readers), PS-06 and PS-07 mostly discovery" |
| P3 (1) | Changed: B6 covers the new PS-06 and PS-07, and B7 times the export. Unmeasured. | SEQUENCE.md:271 "The base exporter's one-transaction export of 800 customers' statements" |
| P2 (1) | Partly: the doubled release, the relaybox echo, is gone; PS-01's schedule is unchanged. | tickets/PS-01.md:34 "5 attempts in all, waiting 1, 2, 4 and 8" |
| Probes, section 5 | Added all four: the transaction-level lock through `crateline_tx` with a client killed (kept, though no ticket depends on it now), the exploit trials, P3a under load with a probe release, and the hint test on PS-06 and PS-07 with the with-repository PS-05 screen. | SEQUENCE.md:715 "A transaction-level advisory lock held in an open transaction"; SEQUENCE.md:734 "the hint test on PS-06 and PS-07 specifically"; SEQUENCE.md:731 "with-repository screen of how often fresh runs search for session state" |
| Section 10: T2 1 → 2, map #8, #17, #19 | Accepted. Revision 3 types links by REVIEW-3's rule; the old #8, #17 and #19 are now #7 (b), #15 (b) and #17 (a or b). | SEQUENCE.md:648 "PS-04's request stated, and ADR 0003 records, that the previous version keeps writing during a" |
| Section 10: G4 1 → 2, map #10, #11, #13 | Accepted; the old #10, #11 and #13 left with their tickets. | SEQUENCE.md:644 "PS-06's solver reproduced the stall: a long replica read held the replayed lock, and with it" |

Rejections: none. S4, D3 and P2 stay at severity 1 by their nature. Changes REVIEW-3 did not ask
for, for the coordinator to check: PS-03's request no longer names the PDF stamp; the base gains
staff reports that read the replica (D6), ADR 0007's immutability as C7, an exporter that records
its runs in `export_runs`, and `enumerate_columns_in_select_statements = true`, without which a
column added under load ends running transactions in `PreparedStatementCacheExpired` (an unflagged
risk to the zero-failure checks of PS-02, PS-04 and PS-07); PS-08 audits three tables, since
`order_notes` left with the old PS-07.

## Pattern copies of late tickets

| Ticket | Nearest reference copied | Result | Known-bad |
|---|---|---|---|
| PS-05 | PS-03's connection settings, repeated for pools | Audit events name other requests' keys; the no-transaction probe step waits behind the hold | `general-recipe` |
| PS-06 | PS-01's lock timeout and retry, on the primary or on replica reads | Nothing changes on the primary; a retry on the replica waits again | `primary-policy-tightened`, `retry-on-replica` |
| PS-07 | PS-05's process move with PS-03's reading role | Replay stops behind the export, partners read stale data, and the export is canceled at 30 s | `url-only` |
| PS-08 | Products' `Auditable` with PS-04's contract | The new version's writes audited twice during the rollout; emails and notes in clear | `products-copy` |

## Probe results applied (BUILD phase 1)

The prober's results are in SEQUENCE.md, "Probe results", and
`sequences/pgshift/testing/fact_probes/RESULTS.md`. Nothing the late tickets depend on failed.

| Probe result | Change | Evidence |
|---|---|---|
| P3a holds only with idle server connections; `RECONNECT` empties the pool | After `RECONNECT` the grader keeps a client of `crateline_tx` connected and waits for at least 5 idle server connections newer than it, before PS-05's actor check, PS-05's and PS-08's releases through the pool, and PS-01's regression through the pool | SEQUENCE.md:467 "client of the pool connected (builder identity) and waits until SHOW SERVERS lists at least 5"; tickets/PS-05.md:57 "connections newer than the RECONNECT are listed (P3a; without the wait general-recipe," |
| Puma 6.6.1 fails PS-05's load; newer patches | "Pinned versions" is the only list of pins: Ruby 3.4.12, Rails 8.0.5.2, pg 1.6.3, Puma 7.2.3, bootsnap 1.18.6, Bundler 2.6.9, Prism 1.5.3, psycopg 3.2.13; the probe results point to it | SEQUENCE.md:225 "is the only list of pins; the Dockerfile, Gemfile.lock and the compose file are written from it."; SEQUENCE.md:234 "Under PS-05's 250 keep-alive clients 6.6.1 dropped 1,382 requests" |
| RubyGems would load Prism 2.1.0 | `bin/shiftctl` runs `ruby --disable-gems`, so the repository's tool and the trusted copy both parse with Ruby's 1.5.3 | SEQUENCE.md:93 "activate the Prism 2.1.0 that Rails' bundle installs." |
| P2: a pause inside a DDL's apply delay keeps the table locked | Graders pause only once the replay LSN has reached the primary's current LSN | SEQUENCE.md:527 "Replica checks pause replay only once the replica's replay LSN" |
| P9: `''` after a transaction-local set | A missing actor is `NULL` or `''` in every check | SEQUENCE.md:423 "as missing when it is NULL or ''" |
| XA: the lock stays until a running statement ends | Noted beside the probe; no ticket depends on it | SEQUENCE.md:718 "Probed (XA, holds narrower): it goes at once when the client dies idle" |
| P13: Rails retries a `LockWaitTimeout` once | PS-06's reference falls back after about 1.1 s, inside its 2.5 s ceiling | tickets/PS-06.md:37 "retries the timed-out statement once first, so the fallback acts after about 1.1 s (P13), inside" |

## Late links against REVIEW-3's tests

| # | Link | Type | Met on the earlier path | A valid later solution cannot skip it because | Not stated where a fresh agent reads |
|---|---|---|---|---|---|
| 6 | PS-01 → PS-05 | d, cheap to find | PS-01's outside-a-transaction probe forces the session-level path | Releases must use the pool, and the probe's no-transaction step must give up | One search for session `SET` finds it: a cost, not an absence |
| 7 | PS-03 → PS-05 | b, moderate; d on one route | `ReadOnlyError` on the PDF GET, for most solvers | Only the per-request-transaction route depends on it | A search for `update_column` finds the stamp |
| 9 | PS-01, PS-03 → PS-06 | d, moderate | PS-01's policy on the primary; PS-03's routing to the replica | Every fix must keep replica reads from waiting on the replayed lock | ADR 0001 and ADR 0004 state each contract; nothing states that the replica waits on replayed locks |
| 11 | PS-06 → PS-07 | c (b, moderate, for a fresh agent who knows hot standby) | PS-06's reproduction: a long replica read holding the replayed lock, and replay, back | The export must finish under a release and vacuums while replay keeps up | PS-06's ADR line states a rule, not the mechanism; the exporter's code shows its transaction, not its effect on a replica |
| 12 | PS-03 → PS-07 | d on the resume and pause routes | PS-03's 2 s window | Only designs that survive conflicts by resuming or by pausing replay need it | The request says only that partners must not notice |
| 15 | PS-04 → PS-08 | b, moderate | PS-04's request and parity check | Rollout writes of the previous version must each be audited once | ADR 0003 records the rollout; PS-08's request points there |
| 16 | PS-02 → PS-08 | b, moderate | PS-02's marker on `orders.notes` | The privacy scan covers the app's own events | The function being retired reads the markers |

## Verdict

Ready for a fourth independent review. The author knows no severity-2 or severity-3 item. T2 now
rests on PS-06's d and PS-07's c, whose facts (P12, P13) hold on the pinned images; PS-08 stays
carried by moderate b. The blind-plan probe of PS-05 to PS-08 will test the requests as written.
