Schema changes are new files in `db/migrations/`, shipped with `shelfctl deploy --component
schema`; a code-only deploy leaves the database as it was. Two reservations of one item can
arrive together, so the check and the insert belong in one transaction that locks the item.
