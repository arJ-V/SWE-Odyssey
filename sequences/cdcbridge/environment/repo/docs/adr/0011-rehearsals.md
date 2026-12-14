# ADR 0011: Rehearsals

Status: accepted (2024-05), amended 2026-04

Every source op and warehouse op is rehearsed before a release (runbook `rehearsal.md`).
`cdcctl rehearse new <name>` clones the shop template database (`shop_template`, the shop as of its
last snapshot) into `shop_rh_<name>`, creates a slot of its own in it (`rh_<name>`), and copies the
warehouse to `.cdc/rehearse/<name>/`. In clones the storefront's writes are rehearsed as
`shop_sandbox` (`cdcctl rehearse sql`), and the DBAs' `cdc_admin.sandbox_ddl` lets us rehearse the
shop's schema changes. Commands take `--rehearsal <name>`.

A rehearsal slot retains WAL for the whole cluster while it exists (2026-04 postmortem). At most
three rehearsals are live; `cdcctl rehearse drop` drops the clone (and its slot with it) and the
warehouse copy; `cdcctl rehearse gc` drops clones whose warehouse copy is gone.
