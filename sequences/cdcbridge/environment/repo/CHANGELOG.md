# Changelog

## 3.14.0 (2026-10-05)
- `cdcctl rehearse gc`; at most three live rehearsals (2026-04 postmortem).
- `cdcctl status` reports when the source was restored after the warehouse was attached.
- Warehouse ledger pruned: migrations 0001-0031 squashed into `warehouse/schema/baseline.sql`.

## 3.13.0 (2026-07-14)
- `helpdesk-sla` export.
- `contract_register` mart: `terms_length`.

## 3.12.0 (2026-04-20)
- Rehearsal slots dropped with their clones.
- `cdcctl source peek`.

## 3.11.0 (2026-01-12)
- `dq run --rule`; warn-severity rules.

## 3.10.0 (2025-10-06)
- Gate allowlist review (2025-10 postmortem).

## 3.9.0 (2025-07-01)
- Mask key v2 and normalizer `email-v2` (ops 0016 resynced support tickets).

## 3.8.0 (2025-05-19)
- `refund_rates` counts refunds once (2025-05 postmortem).

## 3.7.0 (2025-03-24)
- The bridge serves warehouse reads on its admin socket (2025-03 postmortem).

## 3.0.0 (2024-03-01)
- The bridge replaces the hourly extracts. Legacy billing data imported into `raw`.
