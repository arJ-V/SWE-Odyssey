# ADR 0003: Review tasks hold the task token; nobody else does

Status: accepted

## Context

When routing sends a claim to an adjuster, the workflow has to stop and wait for a person. Step
Functions does that with a callback task: the step hands out a task token and continues when
someone returns the token with a result.

A token is a bearer credential for the decision. Whoever has it can approve the claim.

## Decision

- The review step (`SendToReview`) calls `cf-route`, which opens a row in `review_tasks`: the
  claim id, a task number, the assignee, `heartbeat_at` and the task token of the waiting step.
- Adjusters never see tokens. They act through `tools/adjuster.py`, which calls
  `cf-complete-review` with the claim id, their name and the decision. `cf-complete-review` looks
  up the task and returns the decision to the workflow with the stored token.
- A token is written to `review_tasks` and nowhere else: not to events, queue messages, logs or
  API answers. The feed on the `review-tasks` queue carries the claim id, the task number and the
  assignee only.
- An adjuster has `review_timeout_sec` (`rules/settings.yaml`) to decide. The step's timeout is
  taken from the execution input, which `cf-intake` fills from that file.
- Tasks are handed out in the rotation of `rules/adjusters.yaml`; a claim in the high fraud band
  only goes to a senior adjuster.

## Consequences

- `claimctl verify` (`H3-task-tokens`) allows token handling only in the files listed in
  `model/token_holders.yaml`, and even there not as an argument to anything that publishes, logs or
  answers.
- `claimctl show-claim` leaves the token out.
- A task's `status` is `open`, `done` or `expired`.
