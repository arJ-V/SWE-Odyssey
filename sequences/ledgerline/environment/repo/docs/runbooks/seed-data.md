# Sample data

`seed/merchants.yaml` lists six sample merchants and their ten merchant accounts with time
zones. `seed/captures.csv` is their history: 60 captures between 2026-01-12 and 2026-01-18.

The `seed` component (`tools/seed.py`) loads each file in `seed/*.csv` once: it puts the rows on
`ledger.fifo` as posting requests with their historical `accepted_at`, waits until they are
posted, builds the statements of those days and records the file as loaded in SSM
(`/ledgerline/seed/<file name>`). Loading through the queue means the sample history went through
the same code as live traffic. More history is another CSV file with the same columns.
