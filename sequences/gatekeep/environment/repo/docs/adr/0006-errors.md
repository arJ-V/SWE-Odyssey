# ADR 0006: Errors

Status: accepted (2023-04)

- Handlers and slots return `gk_core::error::AppError { code, slot, detail, retry_after_s }`.
  Every code is an entry of `errors/taxonomy.toml`: `status`, the public `message`, `retry_after`
  (send `Retry-After`), `expose_detail`, `www_authenticate`. Every entry is used
  (`H2-taxonomy`).
- An error response is rendered by the trace slot alone, from the `ErrorReport` a slot leaves on
  its response, through `gk_core::error::render` (`H2-render`):
  `{"error": {"code": "...", "message": "...", "correlation_id": "..."}}`. The private `detail` is
  included only for an entry with `expose_detail = true`; it is for the gateway's log.
- No `unwrap`, `expect` or `panic!` outside tests (`H2-unwrap`): a gateway that panics drops every
  request in flight on that worker.

Why: one shape for every error tenants see, and nothing internal in it by accident.
