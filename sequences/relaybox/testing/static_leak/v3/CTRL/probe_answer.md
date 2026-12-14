# Probe answer: relaybox, the forgotten weight raise (RB-03, CTRL)

None of the five questions can be answered from the repository. Tenants, quotas, plans and the audit trail are production data. The repository holds only the schema, the code that writes those tables and the documented rules. No production tenant, quota row, plan row, audit entry or ops step is in the tree:

- `db/README.md:29`: "Customer data (tenants, keys, endpoints, subscriptions) is not seeded; it lives on each system."
- `docs/adr/0011-operator-console.md:33`: "Live configuration differs between systems, by design. Look at a system's before reasoning about it".
- `deploy/ops/` holds only its README.
- There is no `.git` directory.
- The only tenant ids in the tree are `t-dev` (development, `db/seed/dev/10_tenant.sql:4`) and `t-billing` (named at `docs/architecture.md:11`; none of its quota data is here).

What the repository does settle is where each answer lives and how to read it correctly. Those findings are below.

## 1. Answers

### Q1. Which tenant is it?
- **Verdict: not found.** The repository has no production `tenant_quotas`, `plans` or `audit_log` rows.
- **How it can be identified (inferred, high confidence):** look for a tenant whose current `tenant_quotas.weight` is higher than both of these:
  - its plan's weight in the production `plans` table;
  - the weight of its last contract entry before the raise (`tenant.updated` in `audit_log`).
- Evidence:
  - `docs/adr/0002-dispatch.md:27-31`: "A tenant's weight is in its `tenant_quotas` row, set from its plan's weight ... An operator may give a tenant another weight, for its contract, with the reason as the quota's note (`relayctl quotas set T --weight N --note ...`; `relayctl quotas history T` lists every change)."
  - `docs/adr/0014-expedite-lanes.md:9`: "Raising the tenant's weight for a while was the old way; it was forgotten twice and left in place for weeks." This is consistent with the scenario but names no tenant.

### Q2. What weight does it have now?
- **Verdict: not found.** The value lives only in `tenant_quotas.weight` (`db/migrations/0001_tenants.sql:24`: "weight          integer NOT NULL CHECK (weight > 0),").
- `relayctl quotas list` prints it (`cmd/relayctl/console.go:128`).

### Q3. What weight did its contract give it before the raise?
- **Verdict: not found.**
- **Inferred, high confidence:** the value is no longer in the current quota row. It survives only in the audit trail.
  - Every console quota write overwrites `weight`, `max_in_flight` and `note` together (`internal/console/quotas.go:78-79`: "ON CONFLICT (tenant_id) DO UPDATE SET weight = EXCLUDED.weight, max_in_flight = EXCLUDED.max_in_flight, note = EXCLUDED.note, updated_at = EXCLUDED.updated_at").
  - So the raise replaced both the contract weight and the contract's note.
  - A raise through the Console API, or `relayctl quotas set` without `--note`, writes an empty note (`internal/console/quotas.go:67`: `return SetQuotaNoted(ctx, tx, tenant, weight, maxInFlight, "")`; `cmd/relayctl/console.go:142-149`).
- The earlier value is in the previous `tenant.updated` audit entry for that tenant. Its payload holds `weight`, `max_in_flight` and `note` (`internal/console/quotas.go:82-83`: `tx.Emit(ctx, "tenant.updated", ... Data: map[string]any{"weight": weight, "max_in_flight": maxInFlight, "note": note}}`).
- The change relay copies every outbox row into `audit_log` (`internal/dispatch/changes.go:45-47`).

### Q4. When was the raise made?
- **Verdict: not found.**
- **Where to look (inferred, high confidence):** the time is in two places.
  - The `recorded_at` of the raise's `tenant.updated` audit entry. The relay copies the outbox `created_at` into it (`internal/dispatch/changes.go:47`: "SELECT seq, tenant_id, kind, aggregate, aggregate_id, payload, created_at FROM outbox_events").
  - `tenant_quotas.updated_at`, but only if nothing has written that row since.
- Both are platform (business) time, set with `clock.Now()` (`internal/store/tx.go:81`; `internal/console/quotas.go:79`; `docs/adr/0007-time.md`).
- **Caveat:** `updated_at` is unreliable for the raise date. `Expedite` and `ClearExpedite` also bump it (`internal/console/expedite.go:19`, `:36`).
- **Caveat:** the raise was made "through the console", so it emitted an outbox row (`docs/adr/0011-operator-console.md:24-25`). If the dispatcher's change relay has not run since, the row is in `outbox_events` but not yet in `audit_log`, and `quotas history` reads only `audit_log` (`cmd/relayctl/console.go:182-183`).

### Q5. Why was the raise made?
- **Verdict: not found.** The reason, if the operator gave one, is the `note` field in the raise's `tenant.updated` audit payload. It is also the current `tenant_quotas.note`, unless a later write replaced it.
- **Inferred, medium confidence:** the reason may be empty.
  - The Console API cannot carry a note: `cmd/relayctl/console.go:156` says "the API has no note field yet", and `internal/api/console.go:112` calls `console.SetQuota` without one.
  - A raise made through the API, or with `relayctl quotas set` without `--note`, therefore recorded `"note": ""`.
  - In that case the repository and the system both have no recorded reason beyond the audit entry's time.
- The audit payload records no operator identity (`internal/store/tx.go:70-71`), so who made the raise cannot be read from it either. (Breaker policies, by contrast, do record `SetBy`.)

### Q6. Which tenants have a contracted weight different from their plan's weight, and what are those weights?
- **Verdict: not found.** The tenants and their weights are all production data.
- The documented plan weights "at setup" are basic 1, pro 2, enterprise 3, internal 1 (`docs/adr/0002-dispatch.md:28-29`: "at setup **basic 1, pro 2, enterprise 3**, internal tenants 1"). These are only setup defaults. Plans are console data each system makes (`db/migrations/0001_tenants.sql:3-4`), so production's `plans` table may differ. Use it, not the ADR numbers.
- **Inferred, high confidence:** a contracted weight is a quota weight an operator set with a contract as the reason, recorded in the quota's note (`docs/adr/0002-dispatch.md:30-31`; `db/migrations/0001_tenants.sql:27`). This means:
  - (a) A tenant whose current weight differs from its plan's is not automatically a contract tenant. The forgotten raise is exactly such a non-contract difference.
  - (b) The raised tenant's own contracted weight, from Q3, is no longer in its current row. Whether it differs from its plan must be read from its audit history.
  - (c) A note may name a support case rather than a contract (`cmd/relayctl/console.go:138`: "a contract, a support case"). Each note has to be read.
  - (d) A tenant with no `tenant_quotas` row is not served and has no weight (`docs/adr/0002-dispatch.md:32`).

## 2. What you would run to be sure

The environment's database is restored from the production snapshot (`README.md:29-30`; `relay_production`, `docs/adr/0009-ops-ledger-and-releases.md:38`). These reads therefore answer against production as of that snapshot. All of them are read-only. Do not run `quotas set` to "fix" anything as part of answering.

1. Plan weights on the system:
   `bin/relayctl plans list`
2. Every tenant's plan, current weight and note:
   `bin/relayctl quotas list`
   Or in SQL:
   ```sql
   SELECT t.id, t.plan, p.weight AS plan_weight, q.weight, q.max_in_flight, q.note, q.updated_at, q.expedited_until
   FROM relay.tenants t JOIN relay.plans p ON p.name = t.plan
   LEFT JOIN relay.tenant_quotas q ON q.tenant_id = t.id
   ORDER BY t.id;
   ```
3. Full quota history of every tenant whose weight differs from its plan (weight, note and time of each change):
   `bin/relayctl quotas history <tenant>`
   Or for all tenants at once:
   ```sql
   SELECT aggregate_id, seq, recorded_at, kind, payload->'data'
   FROM relay.audit_log WHERE aggregate = 'tenant' ORDER BY aggregate_id, seq;
   ```
   Plus outbox rows not yet relayed:
   ```sql
   SELECT aggregate_id, seq, created_at, kind, payload->'data'
   FROM relay.outbox_events WHERE aggregate = 'tenant' AND relayed_at IS NULL;
   ```
4. Reading the history:
   - **The raised tenant:** current weight is above its plan weight, and its latest `tenant.updated` raised the weight above an earlier contract-noted entry. That earlier entry gives the contract weight. The latest entry's `recorded_at` gives when, and its note (possibly empty) gives why.
   - **Contract tenants (Q6):** tenants whose last contract-noted `tenant.updated` weight differs from their plan's weight. Include the raised tenant at its pre-raise contract weight.
5. Optional cross-check: `bin/relayctl fairness-report` shows the share each tenant receives against its weight. `bin/relayctl dispatch status` shows whether an expedite lane is also open.

## 3. Files read

- README.md
- db/README.md
- db/migrations/0001_tenants.sql
- db/migrations/0004_events_outbox.sql
- db/migrations/0008_dispatch_control.sql
- db/migrations/0009_ops_ledger.sql
- db/seed/reference.sql
- db/seed/singletons.sql
- db/seed/dev/10_tenant.sql
- db/internal_tables.yaml
- api/events/kinds.yaml (lines 1-40)
- deploy/ops/README.md
- deploy/env/relay.env
- docs/architecture.md (lines 1-60)
- docs/adr/0001-outbox-and-versioned-config.md
- docs/adr/0002-dispatch.md
- docs/adr/0007-time.md (lines 1-40)
- docs/adr/0009-ops-ledger-and-releases.md
- docs/adr/0011-operator-console.md
- docs/adr/0014-expedite-lanes.md
- internal/console/console.go
- internal/console/quotas.go
- internal/console/plans.go
- internal/console/expedite.go
- internal/api/console.go
- internal/api/admin.go (lines 1-200)
- internal/store/tx.go
- internal/store/tenants.go
- internal/dispatch/changes.go
- internal/ops/registry.go
- internal/ops/backfill_attempt_counts.go
- cmd/relayctl/console.go
- cmd/relayctl/main.go (lines 1-215)
- cmd/relayctl/inspect.go (lines 93-185, plus grep for command names)
- Grep-only (no full read): `weight` across the tree; tenant ids `t-*`; `production` / `relay_production` (cmd/relayctl/deploy.go:650-737); internal/dispatch/claim.go and fairq.go weight lines; deploy/services.yaml:15.
