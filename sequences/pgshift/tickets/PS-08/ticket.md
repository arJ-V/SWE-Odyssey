Retire the legacy audit triggers: every audited table gets audited by the app, the way products are, so
the audit trail lives in code we can test and change. Nothing changes for the trail's readers.

Release it the usual way. When the release is done, no audited table has an audit trigger,
`audit_record_change` is gone, and `db/audited_tables.yml` says how each table is audited.

`shiftctl verify` must pass.
