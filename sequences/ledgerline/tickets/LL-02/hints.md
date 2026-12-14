- The poster looks up a request's record and treats it as new once the record is older than a
  few minutes; the record is then written after the posting, outside the ledger transaction.
  Two deliveries can both post, and a late one always does. The record has to be claimed inside
  the posting's own transaction, on the condition that its key is new.
- The intake's deduplication id is built from the request body and the current minute; it should
  come from the request's identity, and the answer to a repeat should be the first attempt's.
- `tools/replay_dlq.py` gives each replayed request a new client reference, which makes every
  replay a new posting.
- In production, 37 requests from the 2026-02-24 outage are on `ledger-dlq.fifo`
  (`bin/ledgerctl dlq peek`); 22 of them had been posted before the outage (their idempotency
  records and entries exist), 15 had not. Draining them belongs in a release step, so every
  environment gets it.
