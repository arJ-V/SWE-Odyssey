Changes to live data go in the ops ledger (`db/ops/`), which every deploy applies once, after the
migrations; releases are redeployed from the repository, so a backfill made by hand never reaches
another environment. The notification belongs after the reservation's transaction commits.
