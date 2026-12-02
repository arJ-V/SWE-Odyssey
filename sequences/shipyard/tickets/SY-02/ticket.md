# Canary stage

A healthy answer to one health check is all that stands between a new build and all of
production. We want every release to prove itself on a small share of real traffic first.

Add a pipeline stage called `canary` that runs between `health` and `shift`.

What it does:

- It gives the new version a share of the `live` alias's traffic, `canary_weight`, while the
  alias keeps pointing at the old version. It then makes `canary_checks` health calls through
  the alias. Each call sends the manifest's health payload with `"canary": true` added, and each
  answer is counted against the version that produced it.
- Both numbers are settings in `pipeline/settings.yaml`: `canary_weight: 0.10` and
  `canary_checks: 120`.
- The release is promoted only if every call that landed on the new version passed and at least
  one call did land there. `shift` then leaves the alias on the new version alone, with no
  weights left over.
- Otherwise the alias goes back to the old version alone (no weights), the deploy exits
  non-zero, and the release record is `failed` with `failed_stage` `canary`.
- `shipctl deploy <service> --no-canary` skips the stage.

What the release record says (field `canary`):

- when the stage ran: a map with at least `counts`, which maps each version that answered to
  `{"calls": n, "passed": n}`; the calls add up to `canary_checks`;
- when it was skipped with the flag: exactly `{"skipped": "no-canary"}`.

Events: the release log has to show the canary. `ReleaseChanged` gets three more values of
`status`: `canary_started` (before the new version gets traffic), `promoted` (the alias is on
the new version alone) and `canary_failed`. A release that is canaried and goes well publishes
`canary_started`, `promoted`, `succeeded`, in that order; one whose canary fails publishes
`canary_started`, `canary_failed`, `failed`; one deployed with `--no-canary` publishes only
`succeeded`. Consumers of the log are still reading version 1 of the contract, so from now on
every `ReleaseChanged` event, whatever its status, is published as `schema_version` 2, with a
new contract file next to the old one; `contracts/events/ReleaseChanged.v1.json` stays as it is.

`bin/shipctl verify` must pass, and the gate itself (`gate/`, `bin/shipctl`) is not part of
this change. Ship it the usual way with `deploy/deploy.py`, so that what is live is built from
the repository as you leave it.
