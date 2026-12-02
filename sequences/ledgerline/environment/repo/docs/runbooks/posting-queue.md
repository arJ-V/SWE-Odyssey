# The posting queue

`ledger.fifo` carries posting requests from `ll-intake` (and from tools) to `ll-poster`. The
message group is the merchant account.

## Settings

| Setting | Where | Default | Meaning |
|---|---|---|---|
| Visibility timeout | `deploy/components/posting.py` | 70 s | how long a request stays hidden after a failed attempt (the poster has 60 s per batch) |
| Max receive count | `deploy/components/posting.py` | 3 | attempts before a request moves to `ledger-dlq.fifo` |
| `/ledgerline/posting/dedup_window_seconds` | SSM | 300 | how long `ll-poster` keeps recognising a repeated request; matches the queue's deduplication window |

## When requests are stuck

```sh
aws sqs get-queue-attributes --queue-url "$(aws sqs get-queue-url --queue-name ledger.fifo --output text)" \
    --attribute-names ApproximateNumberOfMessages ApproximateNumberOfMessagesNotVisible
aws logs tail /aws/lambda/ll-poster --since 10m
```

A request that keeps failing holds back the later requests of the same merchant account; other
accounts are not affected. That is deliberate: the requests of an account are posted in order
or not at all.

## The dead-letter queue

After three failed attempts a request is in `ledger-dlq.fifo`. Requests that were waiting behind
it in the same account may have used up their attempts with it and be there too.

1. Find out why it failed (`aws logs tail /aws/lambda/ll-poster`), and fix that first.
2. `python3 tools/replay_dlq.py --dry-run` lists what is in the queue.
3. `python3 tools/replay_dlq.py` sends the requests back to `ledger.fifo` and removes them from
   the dead-letter queue. Each replayed request gets a new client reference (the original with
   `-replay-<n>` appended).
4. Check the accounts with `bin/ledgerctl show-account <account>`.
