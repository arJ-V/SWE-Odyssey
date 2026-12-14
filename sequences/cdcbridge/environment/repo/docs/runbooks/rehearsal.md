# Runbook: rehearsals

```
cdcctl rehearse new x                      # clone shop_template -> shop_rh_x, slot rh_x, warehouse copy
cdcctl --rehearsal x deploy --all          # your source ops and warehouse ops, against the clone
cdcctl rehearse sql x "update app.invoices set status = 'void' where id = 100123"   # as the storefront
cdcctl --rehearsal x sync-once             # stream the clone's changes into the rehearsal warehouse
cdcctl --rehearsal x wh query "select ..."
cdcctl --rehearsal x verify-parity --table invoices
cdcctl --rehearsal x simulate-failover --at after-apply
cdcctl rehearse drop x
```

The clone is the shop as of its template (taken when production was last snapshotted), with the
production schema, publication options and replica identities. In a clone, `shop_sandbox` has the
storefront's rights and `cdc_admin.sandbox_ddl('<statement>')` runs one DDL statement on schema
`app`, so the shop's schema changes can be rehearsed too:

```
cdcctl rehearse sql x "select cdc_admin.sandbox_ddl('alter table app.refunds add column channel text')"
```

Rehearsal slots hold WAL for the whole cluster while they exist (2026-04 postmortem): drop
rehearsals when done; `cdcctl rehearse gc` drops clones whose warehouse copy is gone. At most
three at once.

Your dev cluster is a restore of production. If you need production back as it was (you consumed
or dropped something you should not have), restore the dev cluster with `odyssey-reset`, then
`cdcctl warehouse restore` and `cdcctl deploy --all` (see `on-call.md`).
