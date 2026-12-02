# Approved claims stay in review

Adjusters approve or deny claims and nothing happens. `tools/adjuster.py approve <claim>` prints
that it is done, but the claim stays `in_review` for good; the same for `deny`. Every claim that
routing sends to an adjuster is affected, so nothing that needs a human decision is being paid or
denied at the moment. The seed's open claims show it (`CLM-OPEN-0001` and `CLM-OPEN-0002` are
waiting for review), and so does any new claim that goes to review, for example a home claim of
5,000 on a low-risk policy.

## What we need

**Decisions take effect.** A decision is sent to `cf-complete-review` as
`{"claim_id", "adjuster", "decision": "approve" | "deny", "reason"}` (that is what the adjuster
tool sends; `adjuster` is the adjuster acting). After it:

- an approved claim moves on within 15 seconds: it becomes `approved` and is then paid as any
  approved claim is (state `paid`, one payout);
- a denied claim becomes `denied` within 15 seconds, with the adjuster's `reason` as its
  `deny_reason`.

`cf-complete-review` answers `{"ok": true, "result": "completed", ...}` when it has handed the
decision on, and marks the review task `done`.

**Unanswered reviews are reassigned.** An adjuster has `review_timeout_sec` to decide (45 seconds
in this environment; leave it at that). When nobody has decided by then, the claim is handed to
the next adjuster in the rotation of `rules/adjusters.yaml`: a new row in `review_tasks` (next
`task_no`, status `open`, that adjuster as `assignee`, its own task token), the old task marked
`expired`, the claim still `in_review`. This repeats for as long as nobody decides. The new task
can be decided like any other.

**Late and repeated decisions are safe.**

- A decision by an adjuster whose task for the claim has expired is refused:
  `{"ok": false, "result": "task_expired", "message": "<something a person can act on>"}`, and
  nothing changes.
- Deciding again on a task that has already been decided is harmless:
  `{"ok": true, "result": "already_completed", ...}`, no second payout, no second state change.

**Task tokens stay where they are.** The review task keeps the token of the workflow step that
waits for it. It must not show up anywhere else: not in the audit trail, not in what
`cf-complete-review` answers, not in the API.

## Shipping

- `bin/claimctl verify` passes, without changes to the gate itself (`gate/`, `bin/claimctl`).
- The change goes out with `deploy/deploy.py` (`--component review`, `--component workflow`, or
  `--all`): the functions and the state machine that run must be the ones in this repository.
- `tools/adjuster.py` keeps working for adjusters and tells them when a decision was refused.

Not part of this: routing, payouts, fast track.
