# ADR 0001: The slot stack and the configuration snapshot

Status: accepted (2023-04)

## Slots

Every request passes a fixed stack of slots: trace, normalize, auth, tenant, limits, policy, then
the proxy (or one of the gateway's own routes). `gateway/stack.toml` lists them in order, each with
the request extensions it **provides** and **requires** (`TraceCtx`, `ClientAddr`,
`NormalizedPath`, `RouteMatch`, `Principal`, `TenantCtx`, `LimitGrants`). Errors flow back as
`ErrorReport` on the response.

Rules:

- A slot reads only the extensions it requires, and an earlier slot provides each of them. The
  limits slot counts as reading the extension of every key kind `gateway/limits.toml` uses, and
  limiter code counts as the limits slot's.
- Layers are applied in one place, `crates/gk-gateway/src/stack.rs`, after every route and the
  proxy fallback have been added; routes are added only in `crates/gk-gateway/src/router.rs`. A
  layer applied to a router covers only what the router holds at that moment, so a route added
  later would skip every slot.
- The trace slot wraps every response body in `TrackedBody` (`gk-core/src/body.rs`). Hooks added
  with `on_complete` (or left as `BodyHooks` on the response) run once, when the body has been
  sent to the end, fails, or is dropped: the response is finished then, not when its head goes out.

`gatectl verify` checks these (`H1-stack`, `H1-slot-contract`); `gatectl audit-routes` shows what
each route goes through.

Why: every security property of the gateway is a slot. A route or layer that bypasses the stack, or
a slot that reads something not yet decided, is how gateways leak.

## Snapshot

All configuration a request needs is one immutable snapshot (`gk-core/src/snapshot.rs`): routes,
upstreams, tenants, the scope catalog, keys and revocations, limiter instances, compiled policy.
It is rebuilt from the database when the gateway starts, on every `NOTIFY gk_config` (each data
component of `gatectl deploy` ends with one) and on `POST /admin/reload`, and swapped in whole.
Each rebuild has a new generation, which `GET /admin/snapshot` reports.

Slots read the snapshot per request, with `snapshot::current()`. A value taken from the snapshot
when the stack is built is never refreshed (`H5-captured-config`).

Why: a deploy must take effect everywhere at once, and never half.
