# ADR 0020: Functions come through one module, with their code version, concurrency and logs in code

Status: accepted (2026-10), after `docs/postmortems/2025-11-18-runaway-import-function.md`

## Context

Many of our services run Lambda functions: payments' worker, billing-export's writer, audit's writer,
fraud's chargeback handler, email's collector and feedback handler. This repository creates their
roles; the functions themselves are deployed by each application's pipeline, with whatever settings
that pipeline chose. Concurrency limits, log retention, batch sizes and timeouts were therefore
nobody's review, and in November 2025 a function outside this repository, sharing the account's
concurrency with all of ours, consumed it in minutes and throttled every function we run for most of an
hour.

All Lambda functions of an account share one concurrency pool. A function with no ceiling that consumes
a large queue backlog scales until the pool is gone, and every other function in the account is
throttled, whichever team owns it. That makes a function's concurrency a platform concern, not only its
owner's.

## Decision

- **A function that this repository manages is a call of `modules/lambda-function/v1.0`.** The module
  creates the function, its execution role (`<function>-exec`), its log group and its queue event
  source mappings and invoke permissions (`modules/lambda-function/v1.0/README.md`). Stacks declare no
  resources (ADR 0001), so there is no other way.
- **The code is a setting.** The function's package (bucket, key and object version) is in the stack's
  `settings`; deploying new code is a change to the version there, planned and applied like any other.
  The module has no `ignore_changes` on the code (`docs/runbooks/module-release.md`), so a function
  updated outside the stack shows in the next plan and the apply puts back the version the settings
  name.
- **A queue consumer has a ceiling.** Every entry of `queues` sets `max_concurrency`: how many
  invocations that queue may drive at once, sized for what the function writes to (a table, an API).
  A function that must always be able to run (tier 0 or 1, ADR 0017) also reserves concurrency
  (`reserved_concurrency`), which both guarantees it capacity and caps it.
- **Failures are per message.** Queue consumers report failed messages one by one
  (`ReportBatchItemFailures`, set by the module); a message that keeps failing moves to the queue's
  dead-letter queue by the queue's redrive policy. The function's timeout is well below the queue's
  visibility timeout.
- **Logs are created with a retention**, by the module, before the function exists, so Lambda never
  creates a log group without one.
- **Environment variables carry names, not secrets.** A secret is read by the function from where its
  owner keeps it (ADR 0019).

## Consequences

- A function's concurrency, timeout, batch size and code version are visible in its stack and in
  review. A change to any of them is a plan.
- Existing functions deployed by application pipelines keep running as they are. Each moves into its
  service's stack when its owners next change it substantially; until then this repository manages only
  its role. A function moves with its current code version in its settings, so the first plan after the
  move changes nothing about what runs.
- The execution role is created by the module, so a moved function's role is a new role, `-exec`,
  next to the role the service's stack had for it. The old role is removed once nothing runs as it
  (ADR 0018: a role without a job is removed).
- `lambda-function/v1.0` has no caller yet. Its first caller is reviewed by team-platform as well as its
  owners, and its service page gets a "Functions" section saying what each function does and what
  limits it.

## Alternatives considered

- **Account-wide reserved concurrency for tier 1 functions only**, leaving the rest to pipelines.
  Rejected: it protects the few from the many but not from each other, and leaves the runaway's cause
  (no ceiling) in place.
- **A separate account for functions.** Out of scope for this repository (`docs/architecture.md`, "The
  account").
