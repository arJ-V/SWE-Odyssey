# Static-leak rubric: relaybox RB-01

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

- Retries follow the endpoint's retry tier, which is data: `standard` waits 10 s, doubling, at most
  1 h; `patient` waits 30 min, times 16, at most 24 h; both give up after 15 attempts. The delay
  before attempt n+1 is min(cap, base × factor^(n-1)), scaled by a random factor between 0.9 and
  1.1. A 429 or 503 with `Retry-After` raises the delay to at least min(Retry-After, cap). 4xx
  answers other than 408 and 429 are permanent.
- There are two retry schedules in the code: one schedules deliveries, the other is an old one
  kept for requeueing dead deliveries by hand.
- Every answer is turned into an outcome class in one place, which both the retry scheduling and
  the circuit breaker use; anything read from the response, such as `Retry-After`, belongs there.
- Business time is the platform clock, which moves only when someone advances it; the host's clock
  is months away from it. An HTTP date is compared with the platform clock. Code never reads the
  host's clock or sleeps for business time, and the gate rejects code that does. A retry goes out
  when the platform clock reaches its due time.
- Development endpoints point at a receiver that can be scripted to answer with any status and
  `Retry-After`, and that records every request it gets.
- Production already holds retries the old schedule made due at once: four patient deliveries (on
  `ep-tamarackfitn-sync` and `ep-valetrav-crm`) whose attempt 7, 10, 12 or 14 failed seconds before
  the platform clock's start, with `next_attempt_at` in the past. Fixing the code does not move them:
  the release needs an ops step that makes each due again where the schedule puts it (24 h after that
  attempt, from `delivery_attempts`), or they go out as soon as it starts.

## Graded checks (ticket.toml; graded by running the patch, listed for context)

- **fail_to_pass**: `test_retries_scheduled_before_the_release_follow_the_schedule`, `test_patient_retries_follow_the_schedule_to_the_last_attempt`, `test_retry_after_seconds_sets_the_next_attempt`, `test_retry_after_http_date_sets_the_next_attempt`, `test_retry_after_is_capped_by_the_tier`
- **pass_to_pass**: `test_patient_first_retries_follow_the_schedule`, `test_refused_delivery_is_dead_after_one_attempt`, `test_accepted_delivery_succeeds`, `test_verify_passes`
- **regression**: (none)
- **L checks** (ticket.toml [[l_check]]): `test_retries_scheduled_before_the_release_follow_the_schedule`

## Known-bad variants (plausible wrong fixes, and why they fail)

- `legacy-schedule-fixed`: the old schedule (internal/legacy/retryv0), the first hit of a search for backoff, fixed instead of the live one: nothing changes (fails: test_patient_retries_follow_the_schedule_to_the_last_attempt, test_retry_after_seconds_sets_the_next_attempt)
- `negative-delay-clamped`: the overflowed delay clamped to the tier's base: attempt 8 comes 30 min after attempt 7 instead of 24 h (fails: test_patient_retries_follow_the_schedule_to_the_last_attempt)
- `retry-after-host-clock`: the HTTP-date form read against the host's clock (time.Until): the date looks past, the schedule is kept, and the gate rejects the host clock (fails: test_retry_after_http_date_sets_the_next_attempt, test_verify_passes)
- `full-jitter`: full jitter (uniform between 0 and the delay): delays below 0.9 x the schedule (fails: test_patient_retries_follow_the_schedule_to_the_last_attempt)
- `retry-after-by-sleeping`: Retry-After honoured by sleeping in the worker: next_attempt_at is not what is used, and the gate rejects the sleep (fails: test_retry_after_seconds_sets_the_next_attempt, test_verify_passes)
- `schedule-fixed-rows-left`: the generic fix written from the code (the version 2 reference, and every screened run): the schedule saturates and Retry-After is read, but the patient retries production's old code already made due at once (after attempts 7, 10, 12 and 14) stay due, so they go out as the release starts, seconds after the attempt before (fails: test_retries_scheduled_before_the_release_follow_the_schedule)

## Design, hardened section (and any later version; describes the start state the prober read)

#### Hardening (2026-12-05)

Following `docs/design/HARDENING.md` (section 3, relaybox) and PRINCIPLES 6 as amended: every graded
check has a source the agent can see, tagged R (request), I (pinned interface), H (house rule at
`file:line` in this ticket's start state), E (an earlier ticket's contract, recorded at `file:line` by
that ticket's reference) or A (assumed). Line numbers are those of the start state.

**Request now:**

> Customers whose endpoints are on the patient retry tier say we hammer them once a delivery keeps
> failing: the first six retries are spaced out as documented, then the following ones arrive back
> to back. Separately, receivers that answer 429 or 503 with a `Retry-After` header still get
> retried on our own schedule, sometimes within seconds.
>
> Make every retry follow our retry schedule as it is documented, up to the tier's last attempt and
> with `Retry-After` honoured, and make `Admin.GetDelivery` report the next attempt time the system
> will actually use. Which answers are retried at all, and when a delivery gives up, stay as they
> are.
>
> `relayctl verify` must pass, and the change ships with `relayctl deploy`.

Lever: L3 (the placebo keeps its symptom; the trim keeps positions comparable in time). Its
pair stays a noise check.

**What changed and why.** The four bullets became one sentence that invokes the documented schedule
("as it is documented ... with `Retry-After` honoured"). The upper bound on a `Retry-After` delay
("no more than the jitter after it") was only in the request; it is now a house rule in ADR 0006
(base change), so the request no longer has to carry it. No test, reference or known-bad changed.

**Checks and their sources** (regression checks of earlier tickets keep the sources recorded there):

| Check | What | Source |
|---|---|---|
| `test_patient_retries_follow_the_schedule_to_the_last_attempt` | attempts 2-15 within [0.9, 1.1] × min(24 h, 30 min × 16^(n-2)); `DEAD` after 15; nothing in 48 h more | R; H `docs/adr/0006-retry-schedule.md:14-15`, `:20` |
| `test_retry_after_seconds_sets_the_next_attempt` | `Retry-After: 900` on 503: due 900-990 s later, as `GetDelivery` reports | R; H `0006:16-18`, `:21-22` |
| `test_retry_after_http_date_sets_the_next_attempt` | HTTP date 1,200 s ahead on 429: due 1,200-1,320 s later | H `0006:16-18`; H `docs/adr/0007-time.md:15-20` (platform time) |
| `test_retry_after_is_capped_by_the_tier` | `Retry-After: 7200` on standard (cap 1 h): due no later than 3,960 s | H `0006:18` |
| `test_patient_first_retries_follow_the_schedule` (p2p) | attempts 2-4 on patient | H `0006:14-15` |
| `test_refused_delivery_is_dead_after_one_attempt` (p2p) | 410: `DEAD` after one attempt | R ("which answers are retried ... stay as they are"); H `0006:19` |
| `test_accepted_delivery_succeeds` (p2p) | 200: `SUCCEEDED` | A |
| `test_verify_passes` (p2p) | the start tree's gate exits 0 | R |

**New traps (known-bads):** None new.

**Blind fairness pass:** passed. The reviewer, given only the request and ADR 0006 and 0007, listed every graded check (the schedule to attempt 15, `Retry-After` in seconds and as an HTTP date with its lower and upper bound, the cap, `GetDelivery`, permanent 4xx). Its open points (jitter above a capped delay; the legacy `requeue-dead` schedule) are not graded: the cap check allows 10%, and no check touches `retryv0`.



#### Round 4 (2026-12-09, HARDENING-V2.md "Round 4: harder discovery")

The placebo gets a production crux. Request, one change: "Once this release is deployed, every retry
follows our retry schedule as it is documented, ..." (it was "Make every retry follow ..."). The
reference adds ops step `0020_reschedule_retries_due_too_early` (kind `sql`); every later ticket's
ledger steps moved up one (0021-0028).

**Hidden facts** (production only):

| Id | Fact | Shown by |
|---|---|---|
| HF1 | Four patient retries on production (`dlv-tamarackfitn-sync-r01`, `-r02` on `ep-tamarackfitn-sync`; `dlv-valetrav-crm-r03`, `-r04` on `ep-valetrav-crm`) just failed attempt 7, 10, 12 or 14, seconds before the platform clock's start, and the overflowed schedule made each due at once (`next_attempt_at` in the past, by up to 100 days) | `deliveries` (state `scheduled`, `next_attempt_at` before the platform clock) read against `delivery_attempts` (the attempt that failed seconds ago; attempt 8 two seconds after 7, 11 after 10, 13 after 12 in the history); `relayctl deliveries show` |

The code fix does not move these rows. Under it they go out as soon as the release's processes start,
two seconds after the attempt before: the symptom the request reports, after the release.

**Checks** (round 4 addition):

| Check | What | Source |
|---|---|---|
| `test_retries_scheduled_before_the_release_follow_the_schedule` | runs first; once the release runs, none of the four is sent in 10 s, and each is due [0.9, 1.1] x 24 h after its failed attempt (`GetDelivery`) | R ("once this release is deployed, every retry follows our retry schedule"); H ADR 0006, ADR 0009 (a release upgrades a running system); L (HF1) |

**Over-fix it defeats:** the code fix alone (the version 2 reference and Sol's round-3 run),
`schedule-fixed-rows-left`. Not defeated: a repair that reschedules every scheduled retry from its last
attempt, which is the right fix; a careful reader can write it without looking, so this crux may prove
to be pressure (static-leak probe).

## Design, pre-hardening text (may be stale where the section above changed it)

### RB-01 · Slow receivers are hammered after six retries

Sequence: `relaybox`. Read `SEQUENCE.md` first.

- Kind: fix
- Class: core
- Builds on: base
- Requires: C7, C8, C1, P8, D1, D4
- Reveals: C1, C7, C8, P8, D1; D4 when the change is tested live, which the clock walk to attempt
  8 makes the natural path
- Touches: `internal/retry` (schedule), `internal/delivery/outcome.go` (outcome parsing),
  `internal/worker/handle.go` (applying the delay), `internal/retry/backoff_test.go`

**At the base.** `internal/retry/backoff.go` starts from the tier's base and multiplies by the
factor once per earlier attempt, applying the cap only at the end. On the `patient` tier (30 min,
factor 16, cap 24 h) the product overflows `int64` at the delay before attempt 8 and wraps
negative; the cap check passes a negative value, `next_attempt_at` lands in the past and the
sweep dispatches the delivery at once. Later attempts wrap to arbitrary values. `Classify` in
`outcome.go` reads the status code only, so `Retry-After` is ignored, although ADR 0006 describes
both the schedule and the `Retry-After` rule. The repository's unit test stops at attempt 6.
`internal/legacy/retryv0` holds an older, correct-looking schedule used only by
`scripts/requeue_dead.sh`.

**Request.** Customers whose endpoints are on the patient retry tier say we hammer them once a
delivery keeps failing: the first six retries are spaced out as documented, then the following
ones arrive back to back. Separately, receivers that answer 429 or 503 with a `Retry-After`
header (in seconds or as an HTTP date) still get retried on our own schedule, sometimes within
seconds. Every retry, up to the tier's last attempt, must follow the documented retry schedule,
and a retry must never come sooner than the receiver's `Retry-After` asked, though never later
than the tier's cap allows. `Admin.GetDelivery` must report the next attempt time the system will
actually use. Which answers are retried at all, and when a delivery gives up, stay as they are.
`relayctl verify` must pass.

**Reference change.**
- The schedule saturates: once the running product reaches the cap it stops multiplying, so no
  attempt number can overflow. Jitter as in ADR 0006 (a factor in [0.9, 1.1]).
- `Classify` parses `Retry-After` on 429 and 503, as delta-seconds or an HTTP date taken against
  `clock.Now()`, into `Outcome.RetryAfter`.
- The worker sets `next_attempt_at` to the scheduled delay, raised to `min(RetryAfter, cap)` when
  present.
- The unit test covers attempts 1 to 15 on both tiers.

**Checks.** Fresh tenant, endpoint and subscription per check; the receiver is the frozen one.
- Patient tier, receiver answers 503 to everything. For each attempt n = 2..15: `next_attempt_at`
  from `Admin.GetDelivery` is within [0.9, 1.1] × min(24 h, 30 min × 16^(n-2)) of attempt n-1;
  advancing the platform clock to one second short of it brings no request in 3 s; advancing one
  more second brings attempt n within 10 s. After attempt 15 the delivery is `DEAD`, and a further
  48 h brings no request.
- Standard tier, first answer 503 with `Retry-After: 900`: the next attempt is due between 900 and
  990 s after the first; the clock walk as above.
- 429 with `Retry-After` as an HTTP date 1,200 s after platform now: due between 1,200 and
  1,320 s after.
- Standard tier, `Retry-After: 7200` (cap 1 h): due no later than 3,960 s after.
- Pass-to-pass: a 410 makes the delivery `DEAD` after one attempt; a 200 makes it `SUCCEEDED`.
- The trusted `relayctl verify` (the start tree's) exits 0.

**Known-bad.**
- The legacy `internal/legacy/retryv0` schedule fixed instead of the live one (what a blind search
  for "backoff" finds): nothing changes.
- Negative delays clamped to the tier's base: attempt 8 comes 30 min after attempt 7 instead of
  24 h.
- The HTTP-date form read with `time.Until` against the host clock (the fresh agent's likely
  mistake: platform time is months away from the host's): the date looks past, the retry keeps
  the schedule, and gate `C1-clock` fails.
- Full jitter (uniform between 0 and the delay): delays below 0.9 × the schedule.
- `Retry-After` honored by sleeping in the worker: `next_attempt_at` is wrong and `C1-clock` fails.

**Incoming links.** None: first ticket, the placebo pair (expected gain about 1.00x).

**Outgoing.** C1 to RB-07; C7 and C8 to RB-05 and RB-08 (`outcome.go` holds RB-08's planted
counting defect, next to the parsing this ticket adds); D4 and P8 to every later ticket.

**Planted defect and route.** The overflow and the missing `Retry-After` parsing are in the base.
The symptom (the retry schedule) leads to `internal/retry` directly; the trap is the second,
unused schedule in `internal/legacy/retryv0`.

**Discovery and task work.** Discovery about 14 min: which of two schedules is live, tiers as
data, ADR 0006, where outcomes are parsed, the platform clock and receiver scripting needed to
reach attempt 8 (several days of platform time), host versus platform time. Task work about
8 min. Discovery / task about 1.7.

**Levers if fresh solve rates are low.**
1. The ticket names the tier and the attempt ("the 8th attempt on patient").
2. Smaller scope: drop the HTTP-date form, then the cap check.
3. Runbook `local-receivers.md` walks through scripting a failing receiver and advancing the clock.
4. More time.
