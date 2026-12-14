# 2026-01-09: A platform key leaked in a public CI log

## Summary

A platform key with `deliveries:read` and `deliveries:replay` was printed in the log of a public CI
run of an internal tool's open-source fork. It was there for 6 hours before a secret scanner
reported it. The audit trail and key usage show the key was not used by anyone else.

## Impact

- No customer data was read or replayed with the key: its last use before the roll was the CI job
  itself.
- 20 minutes of the tool's own jobs failed after the roll, until its owners switched secrets.

## Timeline (UTC)

- 02:14 A CI job prints its environment while debugging a test; the key is in it.
- 08:20 The repository host's secret scanner reports a string starting `rk_`.
- 08:31 The key is rolled (`relayctl keys roll`); the owner gets the new secret through the secret
  store.
- 08:40 Usage is checked: `relayctl keys show` gives the last use; the audit trail shows no change
  made with the key that day.
- 08:51 The tool's jobs run again with the new secret.

## What happened

The tool printed its environment on a failing test. The CI system masks secrets it knows by name;
this one was copied into a variable with another name.

## Why it was possible

The key had more scopes than the tool needed (it only reads deliveries), and nothing reviewed
platform keys' scopes.

## What went well

- Key secrets start with `rk_`, which the scanner recognises.
- Rolling a key gives its owner a replacement in the same step that ends the old one.
- Key usage told us at once that nobody else had used it.

## What we changed

- The quarterly key review (docs/runbooks/key-review.md).
- The tool's key now has `deliveries:read` only.
- Key changes record a note, so a review can tell why a key has the scopes it has.

## Open actions

None.
