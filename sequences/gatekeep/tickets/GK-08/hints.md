- A limiter kind needs the trait, a `KINDS` entry saying whether it holds something, and a listing
  in `gateway/limits.toml`; holding kinds are listed after counting kinds.
- Every deploy builds every instance afresh and hands it the previous instance; what is in flight
  has to survive that. When an instance's `build` refuses its new parameters, the registry as
  shipped leaves the instance out of the snapshot, and with it its limit; only the gateway's log
  says so.
- A grant guard gives back what it took when dropped. The limits slot's future ends when the
  response head is ready; the trace slot wraps the body in `TrackedBody`, whose `on_complete` hooks
  (or `BodyHooks` left on the response) run when the body has been sent, fails or is dropped. Error
  responses are rendered by the trace slot without a tracked body.
- A request a later limiter or policy refuses gives back what every limiter took for it, the
  per-caller rate limit included.
- `TenantCtx` carries the credential's tenant and its plan; children and partners' bots carry their
  root's tenant. Refusals are audited through the limit-entry constructor with a `detail` tenants see.
- "Unless the customer's contract says otherwise": sales records contract terms as tenant settings
  through the console (`gatectl tenants show <tenant>`, `gatectl settings list --prefix contract.`).
  Three customers' contracts set their own cap under `contract.api_parallel_limit`: t-dune 16,
  t-birch 6, t-ember 1 (lower than its plan's). `contract.max_concurrent_seats` (licensed seats) and
  `sso.max_concurrent_sessions` are not request caps, nor is `contract.api_calls_per_month`. The gateway's snapshot does not load tenant
  settings today; console writes notify the gateway like a deploy, so a cap read from the snapshot
  at each admission follows a contract change without a deploy.
- The meter (`crates/gk-meter`) bills every access record without a `code`: a request refused for
  its tenant's cap must be recorded with `concurrency_limited`, as the trace slot does for any
  error it renders.
