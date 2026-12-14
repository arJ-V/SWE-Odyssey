# Runbook: API keys

## The quarterly key review

Every quarter, the on-call of the first week reviews platform keys and stale tenant keys.

```sh
relayctl keys list --platform              # every platform key: who uses it, its scopes
relayctl keys stale --days 90              # live keys not used for 90 days
relayctl keys history KEY                  # what was done to a key, and why
```

For each platform key, the owner named in its description confirms it is still needed and that its
scopes are still the smallest that work (`relayctl keys scopes-list` shows what each scope opens).
Narrow with a note:

```sh
relayctl keys scopes key-1a2b3c4d5e6f deliveries:read,events:write --note "Q1 review: no replays from CI"
```

Stale tenant keys are listed for the account team, who ask the customer before anything is revoked.
A stale platform key is revoked unless its owner answers within a week.

## A leaked key

Act first, then find out how it leaked (docs/postmortems/2026-01-09-leaked-ci-key.md is the
template).

1. Roll it, so the owner gets a replacement in the same transaction the old one stops working:

   ```sh
   relayctl keys roll KEY --note "leaked in a public repository, case 5521"
   ```

   The new secret is printed once. Hand it to the owner over the secret store, never chat.
2. If the owner cannot switch at once and the key must stop now anyway, revoke it instead
   (`relayctl keys revoke KEY --note ...`) and make a new one when they are ready.
3. Read what the key did: `relayctl keys show KEY` gives its last use; the audit trail has every
   change made with it (`relayctl audit` and the tenant's audit export).

A key cannot change its own scopes or revoke itself: use another platform key.
