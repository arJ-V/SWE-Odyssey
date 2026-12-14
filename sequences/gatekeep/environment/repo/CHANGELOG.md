# Changelog

## 2026-03-01
- tenant-isolation v4: tenants export their own invoices with the export scope (FIN-212).

## 2026-02-10
- gatectl 5.1.0: `matrix-test` mints children through the gateway; `audit-routes` shows policy per
  route; `traffic` groups access records.

## 2026-02-02
- Access records (ADR 0010): every request the proxy listener routes is recorded in
  `audit.access`, with the policy bundle that decided it; kept 14 days.

## 2026-01-08
- gatectl 5.0.0, the console: `tenants`, `credentials`, `settings`, and `policy push`, `pull`,
  `show` for emergencies (ADR 0011). Tenant settings move into `gk.tenant_settings`. `deploy
  --rehearse` tries a release on a copy of production.

## 2025-11-17
- Token keys can be rotated: a rotated-out key keeps verifying the tokens it signed until it is
  retired (ADR 0002).

## 2025-06-03
- Limits: every deploy rebuilds limiter instances and carries their state over (ADR 0005,
  amended).

## 2025-04-14
- Release builds move to the platform pipeline (ADR 0009); `gate/` added.

## 2025-02-11
- Policy bundles get versions, `supersedes`/`retires` and the lock (ADR 0003, amended).

## 2024-11-05
- Partners' report bots keep HTTP Basic for now (`basic_fallback`).

## 2024-05-14
- ADR 0004, canonical paths.

## 2023-09-04
- Policy layers (ADR 0003): platform, tenant, route.

## 2023-04-18
- First release: the slot stack, root tokens, API keys, `admin_window`.
