# Incident review

Anything people noticed (an outage, data that was wrong, someone able to do what they should not, or
unable to do what they should) gets a written review within a week. The review is for the team that
will meet the next one: what happened, why our system let it, and what we changed so it cannot
happen the same way again. Reviews live in `docs/postmortems/`, one file per incident, named
`YYYY-MM-<what>.md`; the index is `docs/postmortems/README.md`.

## Rules

1. **Blameless.** People are named by role ("the engineer shipping the release", "on-call"), never
   by name. Everyone acted on what they knew; the review asks why that was what they knew.
2. **Customers are not named.** A workspace is "a customer's workspace"; people in it are "an admin
   of that workspace". The support ticket holds the names; the review links nothing that does.
3. **No secrets and no customer data.** No bearer, cookie, password, task title or comment text. A
   token is named by its prefix only if the review needs it at all; usually "the integration's
   token" is enough.
4. **Times in UTC, to the minute**, from records, not memory: the access log (`access_log`), the
   activity log, `ops_audit`, the API's log, the deploy's output. Say which record each time comes
   from when two disagree.
5. **The cause is a mechanism, not a mistake.** "The engineer typed the wrong permission" is what
   happened; the cause is what let a wrong permission ship (the gate checks that a permission
   exists, not that it is the right one). Keep asking why until the answer is something we can
   change in code, a rule or a runbook.
6. **Every action has an owner and a place.** An action is a change to a file in this repository (a
   test, a rule, an ADR, a runbook), or a ticket with an owner. "Be more careful" is not an action.
7. **The review describes what happened, not what should have.** What the system should do lives in
   ADRs and runbooks; the review links them, and says where they were wrong or silent.

## The template

```markdown
# <Short title: what people saw> (<YYYY-MM-DD>)

Status: final | draft
Duration: <first symptom> to <resolved>, <n> minutes
Impact: <who noticed what; how many workspaces or requests; data lost or wrong, or none>

## Summary
Three sentences: what happened, why, what we changed.

## Timeline (UTC)
| Time | What | Source |
|---|---|---|

## What happened
The mechanism, with links to the code and records involved.

## Why it was possible
The causes, each a mechanism (rule 5).

## What went well
Detection, tools and habits worth keeping.

## Actions
| Action | Where | Owner | State |
|---|---|---|---|

## Lessons
What a person working on this code should know that the code itself does not say.
```

## Running the meeting

- The person who led the response writes the draft; someone who was not involved chairs the review.
- Thirty minutes. Read the timeline first, out loud. Most disagreements are about the order of
  events, and the records settle them.
- Ask what each person saw at each step, and what they could not see. The gaps are often the actions:
  a check that stayed green while things were wrong, a log that did not say who.
- Close with the actions table filled in. A review with no actions is fine when the system did what it
  should and a person handled the rest; say so.

## After the review

- Mark the file `Status: final` and add it to the index.
- When an action lands, update its row with the change that made it (the file or the ADR).
- Look at the index once a quarter. Two reviews with the same cause mean the first one's actions did
  not reach it.

## Where the lessons went

Several house rules came out of reviews; the ADRs give the rest of the reasons.

| Rule | From |
|---|---|
| Health is the process only; check the database as a person (`on-call.md`) | [2026-07 migration lock](../postmortems/2026-07-migration-lock-timeout.md), [2026-04 certificate](../postmortems/2026-04-expired-tls-certificate.md) |
| A migration that takes a strong lock on a busy table sets `lock_timeout` (`data-migrations-by-example.md`) | [2026-07 migration lock](../postmortems/2026-07-migration-lock-timeout.md) |
| Limits on what a request may cost, not on request rate (ADR 0014) | [2026-06 retry storm](../postmortems/2026-06-webhook-retry-storm.md) |
| A changed `x-permission` in the contract's diff is a breaking change and is read in review (ADR 0010) | [2026-09 mistyped permission](../postmortems/2026-09-mistyped-manifest-permission.md) |
| Per-item extras are one query per list; polls invalidate one family while visible (ADR 0016) | [2026-10 cache stampede](../postmortems/2026-10-cache-stampede.md) |
