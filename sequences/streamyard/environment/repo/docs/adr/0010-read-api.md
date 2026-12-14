# ADR 0010: The read API

Status: accepted (2025-10).

## Decision

Dashboards and customer service read our tables through `sy-api` (`internal/api`), never with
SQL: JSON over HTTP on `127.0.0.1:8300` behind the platform's proxy, read-only, one resource per
table family. Resources are documented in `docs/api.md`. Money is minor units with a currency
(ADR 0007), times are RFC 3339 UTC, lists take `?limit=` (default 100, at most 1000), errors are
`{"error": {"code", "message"}}` with the HTTP status. A new table that users need gets a resource
in the same release.
