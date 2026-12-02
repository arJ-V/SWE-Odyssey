# ADR 0009: who may write what

**Status:** accepted

**Decision.** The catalogue's data is written by the system's own functions, not by people or by
deploys. The operator identity (the one on the workstation, which is also the deploy identity) is
denied, by the account's policy:

- item writes on `products`, `prices`, `price_cache`, `import_runs` and `sandbox_deliveries`;
- sending to `import-queue` and to the service's other internal queues;
- invoking `mf-importer` and `mf-partner-sandbox` directly.

Reads are never denied. The paths that are open to operators are the ones customers and
merchandising use, plus the functions built for operations:

| To do this | Use |
|---|---|
| Change a price | `PUT /prices/{sku}` |
| Import a file | `tools/upload_import.py` (S3 upload to `mf-imports/incoming/`) |
| Seed an empty account | `tools/seed.py` (invokes `mf-dataops`) |
| Recompute the cache | `feedctl cache rebuild` (invokes `mf-projector`) |
| Switches in `settings` (clock, fault drill, sandbox) | `feedctl clock`, `feedctl drill`, `tools/partner_sandbox.py` |

**Why.** A price that did not come in through the API or an import has no validation, no run
record and no trail. Data operations that need to write (seeding, and later migrations and
backfills) are functions in `services/dataops/`, reviewed and deployed like any other code, and
invoked with `{"op": "<name>"}`.

**Consequences.** New tables that hold prices, and new internal queues, are added to the
account's deny list by the platform team before the change that creates them ships.
