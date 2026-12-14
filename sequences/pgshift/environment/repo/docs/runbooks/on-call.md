# Runbook: on call

Where to start for each thing that pages or that someone reports. Every incident gets a channel, a lead and,
afterwards, a postmortem (`docs/postmortems/README.md`).

| Symptom | First look | Runbook |
|---|---|---|
| Submitted orders have no invoice number | `jobs`: queued `IssueInvoiceJob`s, long-running rows | `worker.md` |
| A partner says it has no events | `bin/partner-feed --check`, `bin/rails partner_events:status` | `partner-feed.md` |
| A partner says it got an event twice | the endpoint's recent attempts (timeouts?) | `partner-feed.md` |
| A release failed | `bin/shiftctl status` | `failed-release.md` |
| The replica is behind | `bin/shiftctl lag status` | `replica.md` |
| No dunning letters on a Monday | `jobs` for `DunningLettersJob`; `GET /staff/dunning?since=` | `dunning.md` |
| Prices look wrong | `bin/rails imports:price_lists`; the products' audit trail | `price-lists.md` |
| A customer cannot log in with a new key | `GET /staff/keys/:id` and its log | `api-keys.md` |
| Orders not booked onto a van | the output of `deliveries:book` (`NOT BOOKED`) | `delivery-slots.md` |
| A wave will not release | another step on the same wave in progress | `pick-waves.md` |
| A report is slow or missing today's orders | the report's `as_of` and `seconds` | `staff-reports.md` |
| The ERP import refuses rows | the dry run's line numbers | `erp-import.md` |
| Month-end statements | the export run in `export_runs` | `month-end.md` |

## Rules for every incident

1. Write down what you see before you change anything: in the incident channel, with times in UTC.
2. Change production only by shipping code or a migration, or with the house's own tools and tasks; a
   change made by hand has no review and no record anyone can find later.
3. Never delete rows from `jobs`, `shift_ledger`, `schema_migrations`, `order_events` or the audit trail to
   make a symptom go away.
4. When customers are affected, tell support early, even if you do not know the cause yet.
5. Hand over in writing when your shift ends: what is known, what is running, what is next.
