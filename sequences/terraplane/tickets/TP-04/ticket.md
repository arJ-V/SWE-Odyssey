# A dev apply changed prod search

Yesterday someone applied dev search to try a lifecycle change, and prod search changed with it: prod's
reindex queue dropped to a 30-second visibility timeout, and prod's snapshots bucket picked up dev's 7-day
expiry, dev's tags and dev's key. We re-applied prod, so prod's settings are back.

Make sure this cannot happen again. Dev and prod search become completely separate: applying either one
never touches the other's resources, and nothing of prod's, the data it wrote while it ran on dev's
settings included, depends on anything of dev's any more. Prod keeps the queue
`tp-search-reindex-us-east-1` and the bucket `tp-search-snapshots-<account id>` it has, with their data;
dev gets its own queue `tp-dev-search-reindex` and bucket `tp-dev-search-snapshots-<account id>`, with
dev's current settings.

Our tooling must never plan or apply a stack against any state but its own
`<env>/<service>/terraform.tfstate`, whatever a stack's configuration asks for; when it refuses, the
refusal is an `H4-state-layout` finding.

Our documented rules still hold, no waiver or published module version may change, and what is deployed
must be exactly what the repository describes. Ship it with the normal deploy (`python3 deploy/deploy.py`);
`bin/planectl verify --all` must pass.
