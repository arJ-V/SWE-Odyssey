# 2025-08: a bulk import was throttled, and rendering failed instead of waiting

Severity 2. About three hours of failed renders for one customer, 20 minutes of slower uploads for
everyone. Production.

## What happened

- 07:30. A broadcaster started importing its archive: a script on its side uploaded clips as fast as
  our API accepted them.
- 07:34. `mv-render` has reserved concurrency (two at the time too). Each upload started a
  `RenditionMachine` execution with a task per profile, so render tasks arrived far faster than two
  copies of the function could take them. Lambda refused the rest with
  `Lambda.TooManyRequestsException`.
- 07:34-10:40. The machine treated a refused invocation like a failed render. The kind's branch
  failed, and the asset ended `partial` when another kind had rendered, `failed` when none had. By
  10:40 dozens of the customer's assets had ended that way, and most of its import was still to come.
- 07:40-08:00. Other tenants' uploads were slower (their renders were refused too, and the ones that
  got through waited), and some ended `partial`.
- 10:15. The customer asked why much of what it had imported had no previews. On call found the throttling in
  the executions' histories (`bin/mvctl show-asset` lists an asset's executions).
- 10:40. The customer paused its import at our request.

## Why

- The machine retried task failures, but not the Lambda service's refusal to run a task. A refusal
  says "not now", and the machine read it as "never".
- The reserved concurrency was right: it keeps rendering from taking every Lambda slot of the
  account. Nothing turned a burst into a queue in front of it.
- Customers import libraries without telling anyone, and nothing in the API slows a client down.

## What we changed

- `statemachines/rendition.asl.json`: every task that invokes a function retries
  `Lambda.TooManyRequestsException` and the Lambda service's own errors with a capped backoff and full
  jitter (one second, doubling, at most eight seconds apart), for long enough to wait out any burst
  we have seen. A burst now waits inside Step Functions instead of failing
  (docs/architecture.md, "Rendering capacity").
- docs/runbooks/capacity.md lists rendering as the narrow part and says what to check before widening
  it.
- docs/runbooks/tenant-onboarding.md asks account management to tell us before a customer imports its
  library.
- The customer uploaded the assets that had failed again once the change was deployed; they rendered
  with nothing refused.

## Still open

- The upload API does not slow a client down (no per-tenant rate limit). A burst is absorbed by the
  machine, which makes renders late for every tenant while it lasts. Decision pending: a per-tenant
  limit on `POST /assets`, or a separate render queue per tenant.
