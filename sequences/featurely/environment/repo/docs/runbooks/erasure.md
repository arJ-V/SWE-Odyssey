# Runbook: erasing a customer, and looking up accounts

The rules are ADR 0012. Erasure is irreversible in this store; the landing area is the store's only
copy of what the producers delivered.

```
python3 tools/erase_customer.py CUSTOMER_ID --dry-run               what would go; nothing changes
python3 tools/erase_customer.py CUSTOMER_ID --request PRIV-NNNN     erase, then survey what remains
python3 tools/erase_customer.py CUSTOMER_ID --verify                what still holds the id (exit 1 if anything)
python3 tools/erase_customer.py --log                               the erasure log
```

`--store landing|offline|online|artifacts` (repeatable) limits a run to some stores, `--json` prints
the survey as JSON. The script uses the environment's `$FEATURELY_HOME`, `$FEATURELY_LANDING` and
online store, like every job.

## A privacy request

1. **The request.** The privacy team opens `PRIV-NNNN` naming one customer id, exactly as the
   services write it (a member profile is `c_NNNNNN:<n>`). One request is one person: an owner's
   request does not cover the members on the owner's plan, nor the other way round. If the request
   names a person by e-mail, the identity team resolves it to ids first.
2. **Producers first.** Confirm in the request that the order, refund, session, support and accounts
   services have erased the customer upstream. A producer that has not lands the customer's events
   again after the store has erased them.
3. **Dry run.** `--dry-run` lists every batch file, table, key and file that holds the id. Check
   that the id is right: an owner's id must not list its members' keys (it never does; if it does,
   stop and page the store's on-call).
4. **Erase**, on the batch host, between nightly jobs (not while `offline-nightly` runs: erasure
   needs the offline store read-write). It takes seconds. The output lists what was removed and
   ends with `nothing of it remains in the store`, or `STILL HELD` and what holds it.
5. **Verify after the next night.** `--verify` exits 0 and prints `nothing remains of ...`. If a
   batch landed overnight with the customer's events, a producer missed the request: tell the
   producer, then erase again with the same request id.
6. **Close the request** with the log's line for it (`--log`): request, when, counts. The log never
   holds the id, and neither do the landing area's tombstones.

## Reading the output

| Store | Where | Means |
|---|---|---|
| `landing` | `<source>/batches/<batch>.jsonl` | events of the customer in that batch file |
| `offline` | `raw.events (<source>)` | the customer's events as ingested (also those of batch files no longer held) |
| `offline` | `snap.<name>__v<k>` | the customer's row in that many runs of that version |
| `online` | a key | one of the customer's keys (values or counters) |
| `online` | a key with count 0 | the encoder builds it for this id but `decode_key` gives it to another entity: left alone; report it to the store's on-call, it means two ids share a key |
| `artifacts` | a file under `exports/`, `scores/`, `reports/`, `labels/`, `train/` | the customer's lines in it |

A note `saved datasets built from a label file it was in no longer reproduce their content hash`
names saved datasets (ADR 0010) whose label file held the customer: tell their owners that
`featctl dataset reproduce` will now report a different content hash for them.

## When erasure refuses

- `the online store's keys are format N, this code's are M`: the store has not been migrated to
  the code's key format. Run `bin/featctl deploy --component online` (a migration rebuilds the
  online store from the landing area, which is why erasure goes there first), then erase.
- DuckDB's `Could not set lock on file ... offline.duckdb`: a job holds the offline store. The error
  names the process; wait for it to finish.
- `... is not a request id`: request ids are letters, digits, `.`, `_` and `-`.

## What erasure does not change

- **Membership records naming an erased owner.** A member's `member_added`, `member_moved` and
  `member_removed` events name the owner of the plan (`owner_id`). They are the member's records
  and stay.
- **Account rows written before.** An export or report row of an account is keyed by its owner. A
  member's counts folded into its owner's row on earlier nights stay in that row; the next night's
  files no longer include them.
- **Manifests.** A rewritten batch's manifest line keeps the producer's `events` count; the
  source's `erasures.jsonl` tombstone explains the difference (`bin/featctl landing ls` shows the
  manifest's count).
- **The workstation sandboxes.** `bin/featctl deploy --all` restores a sandbox from the frozen
  production copy; an erasure run in a sandbox is gone with the next restore. Production is erased
  on the batch host.

## Looking up an account

Which account a profile is on is the directory's answer (ADR 0012), not the id's: a member profile
keeps the id it was minted with when it moves to another owner's plan or leaves its plan.

```
bin/featctl query "SELECT event_time, type, owner_id, reason, batch_id, landed_at FROM stg.accounts
                   WHERE customer_id = 'c_001234:2' ORDER BY event_time, event_id"
```

lists a profile's membership changes. In Python (a job, a notebook on the batch host):

```python
from featurely import config, entities
directory = entities.load(config.load())            # as known at the house clock
directory.owner_of("c_001234:2")                    # the owner of the account it is on
[m.describe() for m in directory.history("c_001234:2")]
directory.accounts(profiles)                        # {owner: [members]} for a set of profiles
directory.moved()                                   # profiles not on the plan their id names
directory.anomalies                                 # changes that did not fit; the latest word won
```

A profile with no change is on the plan its id names. A profile that left its plan is an account of
its own: `owner_of` returns its own id. `entities.load(cfg, at=...)` gives the directory as known at
another moment, as a past night's job saw it.
