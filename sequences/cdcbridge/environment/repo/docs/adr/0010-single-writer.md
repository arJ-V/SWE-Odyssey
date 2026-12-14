# ADR 0010: One writer for the warehouse file

Status: accepted (2024-01)

DuckDB allows one read-write process per file, and a second open (even read-only) fails while it is
held. The bridge, when running, owns `.cdc/warehouse.duckdb` and serves read-only queries on its
admin socket (`.cdc/admin.sock`); `cdcctl wh query` uses the socket when the bridge runs. Every
other command that writes the warehouse (deploy, resync, marts) refuses while the bridge runs:
stop it first (2025-03 postmortem).
