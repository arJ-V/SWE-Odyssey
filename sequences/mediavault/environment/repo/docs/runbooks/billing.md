# Usage report and billing

`mv-billing` (services/billing) makes the nightly usage report and the billing files
(docs/adr/0020-billing.md). They live in the bucket `mv-reports`:

```
usage/<date>/<tenant>.json      a tenant's report: assets, used_bytes, by_state, by_kind, the kinds counted
usage/<date>/_run.json          the run: tenants, how many were recorded, totals, seconds taken
billing/daily/<date>.csv        date, tenant_id, name, plan, quota_bytes, used_bytes, over_quota_bytes,
                                usage_basis, usage_as_of
billing/monthly/<month>.csv     month, tenant_id, name, plan, days, average_used_bytes, peak_used_bytes,
                                quota_bytes, days_over_quota, usage_basis
```

## Rules

- **One run a night.** The operations scheduler starts `nightly` once a day. Do not run `nightly` by
  hand for a day that has a run unless finance asks for it: a second run rewrites every tenant's
  `used_bytes` and the day's billing file (the earlier files stay as older versions).
- **The report reads the catalog, nothing else.** It counts what asset records say they hold, for the
  kinds in `profiles/`. When a figure looks wrong, look at the records (`mvctl show-asset`), not at the
  bucket; if a record is wrong, it is repaired by a release step (ADR 0011), and the next report follows.
- **Billing reads the tenant record.** A billing row is the tenant's `used_bytes` as recorded when the
  file was made. To correct an invoice, correct the figure at its source and make the day's file again
  (`bill` with the `date`); never edit a billing file.
- **Per tenant.** Look at one tenant's report with `show`; the answers of `report` and `nightly` for
  all tenants carry counts, not figures.
- **Development tenants.** Try the report on a development tenant (`report` with its `tenant_id`), not
  with `nightly`.

## Actions

`aws lambda invoke --function-name mv-billing --cli-binary-format raw-in-base64-out --payload '<json>' out.json`

| Payload | What |
|---|---|
| `{"action": "nightly"}` | every tenant's report, `used_bytes` recorded, the day's billing file |
| `{"action": "report", "tenant_id": "<t>"}` | one tenant's report, stored and answered (`"record": true` also writes its `used_bytes`) |
| `{"action": "report"}` | every tenant's report, stored, without recording; answered with counts |
| `{"action": "bill", "date": "YYYY-MM-DD"}` | the day's billing file, from the tenant records as they are now |
| `{"action": "bill", "month": "YYYY-MM"}` | the month's billing file, from the month's daily files |
| `{"action": "show", "tenant_id": "<t>", "date": "YYYY-MM-DD"}` | a stored report |
| `{"action": "runs", "limit": 10}` | the last runs' summaries, newest first |

Dates are UTC days and default to today. Errors answer `{"ok": false, "error": "..."}`.

### A tenant's figure changed more than its uploads explain

1. `show` its reports of the two days and compare `by_state` and `by_kind`. A kind that appears or
   disappears in `by_kind` follows a change to `profiles/`.
2. A change in `by_state` without uploads: assets changed state (a re-render, a failure). `mvctl ls`
   with `--state` shows which.

### The month's file is missing days

`bill` with the `month` reads whatever daily files exist and says how many (`days`). Make the missing
days' files with `bill` and the `date` (they take the tenant records as they are when made, so a late
file shows the figure of the day it was made), then the month again.
