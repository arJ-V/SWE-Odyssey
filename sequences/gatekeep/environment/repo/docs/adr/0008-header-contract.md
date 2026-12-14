# ADR 0008: The header contract

Status: accepted (2023-06)

The proxy builds every upstream request (`crates/gk-gateway/src/proxy.rs`):

- inbound `X-GK-*` headers are stripped (a client cannot speak for the gateway), and so is
  `Authorization` (credentials end at the gateway);
- it sets `X-GK-Tenant` (the credential's tenant), `X-GK-Principal` (the credential's identity,
  ADR 0002) and `X-GK-Correlation`;
- `Host` is the upstream's `authority` (`gateway/upstreams.toml`).

Upstreams trust these headers: they are how a service knows who acted for whom.

On the way back, only the response headers listed in `gateway/headers.toml` pass; anything else an
upstream sends (internal hosts, debug headers) is dropped. The gateway adds `X-GK-Correlation`.
