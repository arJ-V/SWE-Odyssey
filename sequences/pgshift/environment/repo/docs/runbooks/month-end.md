# Runbook: month-end statements

On the 1st at 02:00 the batch host runs `bin/exporter --month <the month that ended>`. For every
customer with invoices issued that month it writes a statement (each invoice's number, issue date,
due date and total, with the reference of the order it bills, under the customer's trading name, and
the balance brought forward from credit control's balance cache): a PDF per customer and `statements.jsonl`, in `$CRATELINE_EXPORT_DIR/<month>/`. Each run is recorded in
`export_runs`.

Finance needs every statement of a run cut at the same moment, so the export reads customers, orders
and invoices in one `REPEATABLE READ` transaction and renders each statement inside it. Statements
are paced for the print vendor (ADR 0007), so a run takes as long as its customers need. It connects to the primary directly
(`config/processes.yml`, `exporter`).

If a run fails, run it again for the same month; the files are rewritten and a new `export_runs` row
is added. Check `export_runs` for the count.

In development `bin/shiftctl up --with-exporter` runs `bin/exporter --staging`, staging's stand-in for
the nightly run: an export of the latest month, about 20 s long, every 30 s.
