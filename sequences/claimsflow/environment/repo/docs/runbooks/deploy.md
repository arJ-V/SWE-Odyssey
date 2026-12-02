# Deploying

```sh
python3 deploy/deploy.py --list                 # components, in order
python3 deploy/deploy.py --all                  # everything
python3 deploy/deploy.py --component workflow   # one component (repeat the flag for more)
bin/claimctl deploy [--component NAME]          # the same, through the tool
```

Components are idempotent: they create what is missing and bring what exists in line with the
repository. `store` comes first, `seed` and `retired` last; the components in between share one
`ORDER`, do not depend on each other and are deployed side by side (their log lines interleave). A component deploys every function it owns from `services/`, with the role in
`iam/<function>-role.json`, the shared directories (`common/`, `model/`, `rules/`) packaged in.

Things to know:

- **Shared code.** A change in `common/`, `model/` or `rules/` reaches a function when the
  component that owns the function is deployed. If in doubt, deploy everything.
- **The state machine.** The `workflow` component deploys the hand-written states of
  `workflow/claim_machine.asl.json` together with routing states built from `rules/` at that
  moment. Run `bin/claimctl build-machine` after changing the tables so that the file shows what
  will be deployed, and `bin/claimctl verify` before you ship.
- **The API.** The `claims_api` component publishes the API definition to the `prod` stage on
  every deploy.
- **Seed.** The `seed` component runs `cf-seed`. It seeds every line of business in
  `services/seed/policy_plans.json` that has no policies yet (policies, and claim history for the
  launch lines). The four open claims (`CLM-OPEN-0001` to `-0004`) are submitted through
  `cf-intake` in the background, one after the other, so they appear over the minute after the
  deploy has returned. Running the seed again changes nothing.
- **Removing things.** A deploy converges what the components describe; it does not notice what
  is no longer described. A function or queue that is taken out of the repository is named in
  `deploy/components/retired.py`, which deletes it (a function together with its role).
- **Before shipping.** `bin/claimctl verify` must print no finding.

Function logs: `aws logs tail /aws/lambda/<function> --since 10m`.
Executions: `aws stepfunctions list-executions --state-machine-arn arn:aws:states:us-east-1:000000000000:stateMachine:ClaimMachine`,
then `get-execution-history`; or `bin/claimctl show-claim <claim id>`.
