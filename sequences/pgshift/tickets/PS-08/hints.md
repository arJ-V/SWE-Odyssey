- Releases are rolling: the version running now keeps writing customers, orders and invoices through the
  expand and the rollout, and it relies on the triggers for its audit events until it stops; the contract
  runs once only the new version serves.
- `audit_record_change()` writes `"[redacted]"` for every column whose comment is `audit:redact`; that
  comment is the only record of which columns are redacted (customers' email, orders' notes, and
  customers' contact_phone, marked by hand in production in 2026). Products' `Auditable` knows nothing of
  it, and writes Rails' own values.
- Production's `audit_record_change()` is not the repository's: a DBA hot-patched it in August 2025 to
  leave `updated_at` out of every event, so an update of `updated_at` alone (a line's change touching its
  order) writes no event. `\sf audit_record_change` shows it; products' `Auditable` still records `updated_at`.
- Production also has a trigger on `feature_flags` (`audit_feature_flags`) that `db/audited_tables.yml`
  does not list; `DROP FUNCTION audit_record_change()` fails (2BP01) while it exists, and flag changes
  (the staff console's upsert) must stay audited. `pg_trigger` lists every trigger on the function.
- The actor is set in each write transaction with a transaction-local setting, because web and releases
  reach the primary through the transaction pool, where a session setting lands on another server
  connection. A transaction can tell the trigger the same way that the app audits it.
- Some writes skip model callbacks: bulk cancel (`update_all`), the worker's reprice (`update_columns`),
  the invoice PDF's download stamp (`update_column`, during a GET), the bank payment import
  (`update_all` on invoices), a credit hold's status switch (`update_all` on customers), the flag upsert and backfills (`backfill_in_batches`, tagged
  `shift:<id>`); the triggers see them today, callbacks would not. Stock levels, jobs and payments are
  not in the trail and must stay out, as must the newer tables (credit holds, waves, stock movements,
  partner events).
- Dropping a trigger takes ACCESS EXCLUSIVE on its table, under the house's lock policy.
