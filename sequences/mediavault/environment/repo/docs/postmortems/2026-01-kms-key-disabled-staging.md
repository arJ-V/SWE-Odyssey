# 2026-01: a key clean-up disabled the content key in staging

Severity 2 (staging; would have been 1 in production). 27 hours. Staging.

## What happened

- Day 1, 02:00. A scheduled clean-up of the staging account, written to remove what test runs leave
  behind, disabled every customer managed KMS key that had not been called directly by anyone for 45
  days. The content key, `alias/mv-content`, was one of them: nothing of ours calls KMS with it
  directly; the storage service uses it on our behalf, and those calls did not count as use.
- Day 1, from 02:00. In staging: every upload failed at the storage service (the presigned PUT was
  refused); the probe could not read originals it was told about; renders failed; delivery links
  answered an error from storage; webhook secrets could not be unsealed. Only development tenants with
  keys of their own kept working.
- Day 1, 08:30. The acceptance checks that run after the morning's staging deploy failed. The deploy
  itself succeeded: the `keys` component ensures that the alias exists, and it did.
- Day 1, 08:30-day 2, 05:00. The errors said `AccessDenied` or `KMS.DisabledException` from the
  storage service, without naming the key, and the first day went into roles and grants
  (ADR 0006 describes exactly this kind of error). Late on day 1 someone compared the key's state
  with the day before.
- Day 2, 05:00. The key was enabled again. Everything stored under it was readable at once; nothing had
  been lost, because a disabled key keeps its material.

## Why

- A key that has encrypted anything is in use for as long as anything under it is stored, whether or
  not anyone calls it. The clean-up measured use by direct calls.
- Nothing of ours watched the state of the keys we depend on: the deploy checked that an alias exists,
  not that its key can be used.
- Errors from storage about a key name neither the key nor its state, so the investigation started
  with permissions.

## What we changed

- docs/runbooks/key-rotation.md: a key that has encrypted anything stays enabled; keys are rotated by
  KMS's automatic rotation, never replaced by moving an alias; what to do when a customer disables
  its own key.
- The staging clean-up skips keys with an alias under `alias/mv-`.
- `bin/mvctl keys list` shows every registered tenant key with its state in KMS, and is in the
  start-of-shift checks (docs/runbooks/on-call.md).

## Still open

- The `keys` component could refuse to deploy over a content key that is not enabled. Not built: a
  deploy that stops does not repair anything either. Owner: the pipeline's maintainers.
- The content key's own state is not shown by any `mvctl` command;
  `aws kms describe-key --key-id alias/mv-content` is the check.
