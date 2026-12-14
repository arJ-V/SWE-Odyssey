# Finance

Finance reconciles the marketplace's takings every morning against the daily export (ADR 0011):
the previous day's orders per store, the refunds created that day, and each store's daily total
from `store_daily_totals`, which must match the stores' till reports. When a day is wrong, finance
asks us to fix the totals and re-runs the export for the day; their reconciliation always takes
the latest run of a day.

Contacts: #finance-data. Tickets: FIN-NNNN.
