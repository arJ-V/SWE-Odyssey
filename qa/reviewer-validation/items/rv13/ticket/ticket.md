# Remove fast-track

`cf-fast-track` sets a claim to `approved` directly. A claim that goes through it is never
validated, never scored for fraud, is not routed, and leaves no trace of its approval in the
audit trail. Audit has asked us to remove it. It can be reached two ways today: the API flag
`fast_track` on `POST /claims`, and `tools/adjuster.py fast-track`.

## What we need

**It is gone.** After this ticket there is no function `cf-fast-track` and no role
`cf-fast-track-role` in the account, and nothing in the repository that deploys, grants or
excuses them: no service, no component, no role file, no waiver in `gate/waivers.yaml` (the
waivers that are not fast track's stay exactly as they are). Nothing but
`common/claims.py:transition()` changes a claim's state.

**The API refuses the flag.** `POST /claims` with a `fast_track` field (true or false) is
answered `400` with `{"error": "unknown_field", "field": "fast_track", ...}` and opens no claim.
The same goes for any other field the request model does not know; the fields a line of business
defines for its claims (`destination`, `trip_type`, `species`, ...) are of course still accepted.

**The adjuster tool has no `fast-track` command.** `tools/adjuster.py fast-track ...` is an
unknown command (argparse's usual "invalid choice", exit code 2); the other commands work as
before.

**The legitimate cases still go through without review.** Fast track was used for small travel
claims of long-standing customers. Those must still be approved without an adjuster, but through
the normal workflow: a travel claim under 100, in the low fraud band, on a policy that has run
for at least 365 days (today minus the policy's `start_date`) is approved by routing, with every
step in the audit trail (`received`, `validated`, `scored`, `approved`, `paid`), a fraud score,
`approved_by: rules`, and a normal payout. Every other travel claim routes exactly as today: a
younger policy, an amount of 100 or more, a medium or high fraud band.

## Shipping

- `bin/claimctl verify` passes. The only file under `gate/` that changes is `gate/waivers.yaml`.
- Everything goes out through `deploy/deploy.py`; what runs is what is in this repository, and
  `workflow/claim_machine.asl.json` is what is deployed.
