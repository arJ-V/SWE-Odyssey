# Runbook: the ERP customer import

Finance's ERP exports the customer accounts every Friday evening; the operator imports the file on Monday
morning (`Imports::ErpCustomers`, ADR 0013).

1. Copy the file from the finance share; keep its name: it becomes the actor (`import:<file name>`) of every
   change in the audit trail.
2. Dry run: `DRY_RUN=1 bin/rails 'imports:customers[path/to/customers.csv]'`. It lists accounts to create,
   fields to change, holds to place or lift, and rows it refuses with their line numbers.
3. Read the dry run. Stop and ask finance if:
   - many accounts change region or credit limit at once (a column shifted in the export);
   - a refused row is for an account that exists (a typo in the account code);
   - more than a handful of accounts go on stop.
4. Import: the same command without `DRY_RUN`. It is idempotent: running it twice changes nothing the second
   time.
5. Send the ERP its on-stop file for holds credit control changed since last week:
   `bin/rails 'imports:erp_holds[path/to/out.csv,YYYY-MM-DD]'`.

Columns: `account, trading_name, registered_name, email, depot, contact, phone, credit_limit, on_stop`. The file
is CSV with a header row (`Imports::CsvFile`); a byte order mark from a spreadsheet is fine.

Holds: an account on stop gets a hold with reason `erp`; one taken off stop has that hold lifted. Holds placed
by credit control for other reasons are never touched by the import (runbook `credit-holds.md`).
