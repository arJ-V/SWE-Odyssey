# Runbook: a failed release

1. `bin/shiftctl status`: the ledger shows the migration's steps, which one failed, its error and the
   runner. `bin/shiftctl locks` shows anything still waiting.
2. Find out why: a lock it waited for (`locks`), bad data, a bug in the migration.
3. Fix the cause. A migration fixed in place keeps its version.
4. Run the release again. SafeMigration picks the migration up from the ledger (ADR 0002).
5. Check the result: `bin/shiftctl status`, and the change itself in the database.

Never delete ledger rows or `schema_migrations` rows by hand during an incident; write down what you
saw in the incident channel first.
