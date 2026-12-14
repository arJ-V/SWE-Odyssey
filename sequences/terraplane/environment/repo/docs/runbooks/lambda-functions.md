# Runbook: Lambda functions

Last reviewed: 2026-10

How functions are managed and why: ADR 0020, after
`docs/postmortems/2025-11-18-runaway-import-function.md`. The module: `modules/lambda-function/v1.0`
(its README has the inputs and an example). Most of our functions are still deployed by their
applications' pipelines, with only their roles in this repository; the rules below apply to functions
in stacks, and the rules marked **(all)** also to the pipelines' functions, which their owners follow in
their pipelines.

## Rules

1. **A function in a stack is a call of `lambda-function/v1.0`.** Stacks declare no resources
   (ADR 0001); there is no other way, and none is needed.
2. **The code version is a setting.** `package` (bucket, key, object version) is in `stack.yaml`'s
   `settings`, and deploying new code is a change to the version, planned and applied. The plan shows
   the function's code changing; that line is the review of the deploy.
3. **(all) Every queue consumer has a ceiling.** Each entry of `queues` sets `max_concurrency`, sized for
   what the function writes to: a table's on-demand limits, an API's rate. A backlog drains at the
   ceiling, not at the account's limit.
4. **(all) Tier 0 and 1 functions reserve concurrency** (`reserved_concurrency`, ADR 0017). The
   reservation guarantees them capacity when another function runs away, and caps them. Size it from the
   function's peak, with headroom; review it when the peak changes.
5. **(all) Failures are reported per message.** The module sets `ReportBatchItemFailures` on every queue
   mapping; the function returns the ids of the messages it failed, never fails a whole batch for one
   message. A message that keeps failing reaches the queue's dead-letter queue by the queue's redrive
   policy.
6. **(all) The timeout is well below the queue's visibility timeout**, at most a sixth of it. A slower
   invocation's messages become visible again while it still works on them, and are processed twice.
7. **(all) Tier 1 consumers alarm on the age of the oldest message**, not only on errors. Throttled
   invocations of a queue consumer are retried, not failed; an error-rate alarm stays quiet while a
   backlog grows.
8. **Logs have a retention**, from the module (`log_retention_days`), created before the function. A log
   group Lambda creates on its own keeps logs forever.
9. **Environment variables are names**, of tables, topics, queues and parameters. A secret is read by
   the function at run time from the system that owns it (ADR 0019); `kms_key_arn` encrypts names, not
   secrets.
10. **Grants are the job's** (ADR 0018). `policies` lists what the function does, on what. The module
    adds what every function needs (its logs, its queues); nothing else is added "for later".
11. **Whoever creates or updates the function passes its role.** That principal is granted
    `iam:PassRole` on the module's `role_arn` output only (`IAM-002`).
12. **The first function in a stack is reviewed by team-platform** as well as its owners, and the
    service page gains a "Functions" section: what each function does, its triggers, its ceiling.

## Moving a pipeline's function into its stack

- The function moves with the code version that runs today in its settings, so that the first plan
  after the move changes nothing about the code.
- The module creates its own execution role (`<function>-exec`). The role the service's stack had for
  the function stays until nothing runs as it, then leaves in its own change.
- The pipeline stops deploying the function in the same release in which the stack starts managing it.
  Two deployers of one function means each deploy undoes the other's.

## When a function runs away

Page team-platform: account-wide concurrency is the platform's (`docs/runbooks/incident-response.md`).
The fastest stop for a function in a stack is a change setting its `reserved_concurrency` lower,
reviewed and applied like any other; for a pipeline's function, its owners' pipeline. Do not delete an
event source mapping to stop a consumer: the queue's messages are then nobody's.
