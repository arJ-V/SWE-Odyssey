# What a teammate would tell you first

- Routing is a table: `rules/routing.csv`, one row per line, amount band and fraud band; the
  Choice states are generated from it (`claimctl build-machine`) and rebuilt from it on deploy.
  `claimctl verify` fails on stale generated states and on gaps or overlaps in a line's amount
  bands, as reported by `workflow/generator.py:coverage()`. A rule that depends on how long the
  policy has run needs a new condition in the table and in the generator, and the value in the
  workflow's state: the validation step reads the policy and can report its tenure.
- Rules are tried in order; the first match wins. An exception has to come before the general
  rule, and the general rows must still cover every amount on their own.
- Deleting a component file does not delete what it deployed. Functions and queues that leave the
  repository are named in `deploy/components/retired.py`, which removes them (a function with
  its role) when it is deployed.
- `gate/waivers.yaml` excuses known findings. A waiver that no longer matches anything is itself
  a finding, so fast track's waivers have to go with it. The role files must agree with
  `model/claim_states.yaml`: only functions that make a move may hold write access to `claims`.
- The API's request models are in `model/api.yaml` (`unknown_fields: ignore | reject`); fields
  that `model/lines.yaml` names for the claim's line are always known.
- A claim's audit trail is built from the events `transition()` publishes, so a claim approved by
  a direct write has a hole exactly there.
