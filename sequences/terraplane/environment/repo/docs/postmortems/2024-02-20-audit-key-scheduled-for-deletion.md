# 2024-02-20: The audit archive's key was scheduled for deletion by a rename

| Severity | Duration | Services affected | Owning team | Commander |
|---|---|---|---|---|
| tier 1 | 9 days latent, 5 hours from detection to recovery | audit | team-security, with team-platform | platform on-call |

## Summary

A change that renamed a resource in the audit stack's code, made to tidy it up before the move to house
modules, planned a destroy and a create of the archive's customer-managed KMS key. The apply destroyed
the old key, which for KMS means scheduling it for deletion, and created a new one; the bucket's default
encryption moved to the new key. Nothing failed: new logs were written under the new key, and the old
logs, still encrypted under the old key, became unreadable without anyone reading them. Nine days later
security's quarterly export of audit logs failed. The deletion was cancelled with 21 days of the window
left, the old key was enabled again, and no log was lost.

## Impact

- Audit logs written before the change could not be read for nine days. Nobody needed them in that
  time except the quarterly export, which ran five hours late.
- Had the deletion window run out, every audit log written before 2024-02-20 would have been
  permanently unreadable: the archive's whole history before that day.
- No customer impact.

## Timeline (UTC)

- **02-20 14:05** The change merges: in the audit stack (then applied with `tools/legacy/tfwrap.sh`),
  the key's resource is renamed to match the bucket's. The review shows the code diff only; tfwrap's
  plan is not part of the review.
- **02-20 14:20** The apply runs from the old CI image. The plan, in the job log, says `1 to add, 1 to
  change, 1 to destroy`: the new key, the bucket's encryption configuration, the old key. The job
  applies with `-auto-approve`.
- **02-29 09:10** Security's quarterly export reads the first objects of the quarter and fails: KMS
  refuses to decrypt with a key in the pending deletion state.
- **02-29 09:40** team-security pages platform on-call. Commander: platform on-call.
- **02-29 10:15** The job log of 02-20 shows the destroy. The key's state confirms the schedule; the
  window has 21 days left.
- **02-29 10:30** The commander decides to cancel the deletion. Cancelling leaves a key disabled, so it
  is cancelled and then enabled, both announced in the incident room first.
- **02-29 10:50** A test read of an object from January succeeds.
- **02-29 11:30** The audit stack's code is changed to describe what now runs: both keys, the old one
  kept for decryption only. Planned, read by a second person, applied: no change.
- **02-29 14:10** The quarterly export completes. All clear.

## What went wrong

- **Renaming a resource destroyed it.** Without a `moved` block (OpenTofu had them, the stack did not
  use them), a new address is a new object and the old address is a destroy. For most resources that
  fails loudly or loses nothing. For a key it is the worst outcome: deletion is delayed and silent.
- **Nobody read the plan.** tfwrap applies with `-auto-approve`, and the review saw only code. The
  plan's `1 to destroy` was in a job log nobody opened.
- **Nothing stopped a destroy in prod.** There was no notion of a protected environment.
- **A key in its deletion window gives no signal to its users.** Encryption of new data had moved to
  the new key, so writes worked; only reads of old data failed, and old audit data is read four times
  a year.
- **The key was declared in the stack itself**, one of dozens of hand-written resources in stacks that
  each did things slightly differently.

## What went right

- KMS's deletion window. Thirty days was enough for a quarterly read to find the problem.
- The old CI job kept its logs for 90 days, so the cause was found in half an hour.
- Cancelling and enabling was done once, by one person, announced first.

## Follow-ups

| Follow-up | State | Where |
|---|---|---|
| Stacks compose published house modules and declare no resources | done (2024-03) | ADR 0001 |
| Protected environments refuse destroys and replacements without a written waiver | done (2024-05) | ADR 0003 |
| The plan is part of every review of a stack change | done | `docs/runbooks/apply.md`, `docs/runbooks/reviews.md` |
| A resource that holds data or decrypts it is never destroyed by a rename or a removal from code | done | `docs/runbooks/deleting-resources.md` |
| Moves within a stack use `moved` blocks or a migration, never a new address | done | ADR 0006, `docs/runbooks/state-operations.md` |
| The archive moves to a house bucket module; old objects are copied under the new encryption before any old key is retired | done (2025) | `stacks/prod/audit/main.tf` |
