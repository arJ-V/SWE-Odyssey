# ADR 0011: The finance export

Status: accepted (2025-12).

## Decision

Finance reconciles against a daily export, `sy-finance-export --day D` (or `streamctl finance
export --day D`), run each morning for the day before:

- the orders placed at every store that day (store-local day, ADR 0004), not cancelled;
- the refunds created that day (UTC day, as payments books them);
- every store's daily total for the day (`store_daily_totals`).

Each run writes a CSV file under the export directory (`SY_EXPORT_DIR`, default
`var/exports/<day>/run-<id>.csv`) and a row of `finance_export_runs` with the file's sha256 and its
totals per currency (orders gross, refunds, daily gross). Finance takes the latest run of a day;
re-running a day writes a new run and never changes an old one. Columns of the file are a
contract with finance: adding one is fine, changing one's meaning needs finance's sign-off.
