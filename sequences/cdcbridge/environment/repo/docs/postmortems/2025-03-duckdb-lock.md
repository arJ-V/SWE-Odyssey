# 2025-03-11: DuckDB lock during an export

**What happened.** The 05:00 finance-ledger export opened the warehouse while the bridge held it.
DuckDB refused the second open; the export job retried in a loop and the bridge, restarted by an
operator, could not open the file either. 50 minutes without either.

**Fixes.** One writer (ADR 0010): the bridge serves reads on its admin socket; commands that write
the warehouse refuse while it runs.
