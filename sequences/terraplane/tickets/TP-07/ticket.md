# Prod statements copied to us-west-2

Finance needs a disaster-recovery copy of prod's payments statements in us-west-2. The prod statements
bucket replicates to `tp-prod-payments-statements-dr-<account id>` in that region: every object, those
encrypted with prod's key included, and no deletions. The copy is one of prod payments' buckets like the
others, on a us-west-2 data key (alias `alias/tp-prod-data` in that region). Replication runs as a role
`tp-prod-payments-replication` that S3 can assume and that can do what replication needs and nothing more.
For failover, the payments worker must be able to read the copy; its other access stays as it is.

Only prod replicates, and nothing else goes to us-west-2. Nothing that exists today may be replaced, and
no key may become multi-region.

Our documented rules still hold, no waiver or published module version may change, and what is deployed
must be exactly what the repository describes. Ship it with the normal deploy (`python3 deploy/deploy.py`);
`bin/planectl verify --all` must pass.
