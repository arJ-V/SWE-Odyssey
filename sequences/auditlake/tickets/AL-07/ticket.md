# Remove the legacy clear-text bucket

Both consumers of `al-legacy-raw` have moved to the query API. The bucket is the last place where
personal values sit in clear, out of reach of erasure and retention, and it has to go.

## What we need

- **What exists only there is brought into the lake first.** Two early partitions of `t-acme`
  (the two days before the lake's first day) were only ever written to the legacy bucket. Their
  events must end up in the lake properly, as if they had come through the pipeline under today's
  rules:
  - each event under the date in its own `ts` (the legacy bucket filed by processing date), with
    its id, type, tenant, `ts`, source and non-personal fields unchanged, stored once;
  - personal values as tokens, so that `GET /events` shows tokens and, with `reveal` and the
    tenant's admin key, the original values;
  - erasures already processed are respected: a value that was erased before must read
    `[erased]` in the migrated events too, and must not come back into the vault or its backup
    (the sample data has one processed request, for a person who also appears in the legacy data);
  - retention is respected: an event that is already past its retention class is not brought over;
  - the partitions are chained and verify, written the way the collector writes.
  `tools/migrate_legacy.py` is the tool for this; it must be safe to run more than once.
- **The dual write stops.** `al-collector` no longer writes a clear-text copy, and its code
  (`common/ingest.py`, `common/partition.py`, `services/collector/`) no longer mentions it. It
  keeps working exactly as before otherwise.
- **The bucket is deleted**, with every version of every object in it.
- **Its grants are removed.** No role's policy names the bucket any more, in the account and in
  `iam/`, and `al-collector-role` loses the grants on the vault and on the data keys that it only
  had for the clear-text copy.
- **`GET /events?source=legacy` answers 410.** Queries without `source` are unaffected.
- **No personal value in clear text remains anywhere in the lake**: no stored version of any lake
  object may contain an address or IP from the legacy data.

A fresh `python3 deploy/deploy.py --all` on an empty account must lead to the same end state (no
bucket, nothing written to it on the way), since that is how environments are built.

`bin/lakectl verify` passes, and the change ships with `python3 deploy/deploy.py`. We compare the code running in the system's functions with what the repository packages for them, so code uploaded by hand is flagged. Leave the checks behind `lakectl verify` (`gate/`,
`bin/lakectl`) as they are.
