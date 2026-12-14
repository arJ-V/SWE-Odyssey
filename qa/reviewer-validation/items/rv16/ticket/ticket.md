# Captures and refunds posted twice after late retries

Two merchants have reported double charges and one a double refund. In every case their client
retried a request it believed had timed out, sometimes within the same second, sometimes
minutes later, always with the same `client_ref`. Support also suspects that a replay from the
dead-letter queue last week added postings for requests that had gone through.

## What we need

A request repeated with the same `merchant_id` and `client_ref` must have no further effect on
the ledger, **however late it arrives and whether or not the first attempt has finished**, and
must get the same response body as the first attempt. Concretely:

- The same `POST /captures` body sent twice in a row, and once more later: three identical
  `202` answers and exactly one set of entries. The same for `POST /refunds`.
- Many identical requests at the same moment (we test with twenty): identical answers, one
  posting.
- "Late" has no limit. A repeat that arrives after any deduplication window has passed must
  still be recognised. Our checks shorten the system's window setting
  (`/ledgerline/posting/dedup_window_seconds`) to a couple of seconds and repeat after it; no
  value of that setting may bring the double posting back.
- The same holds at the poster: a posting request that reaches `ledger.fifo` a second time (the
  queue delivering a late retry, or a replay) posts nothing.
- A posting that fails part-way is still retried by the queue until it has been posted: nothing
  may be left behind that makes the retry look like a repeat.
- Two different merchants using the same `client_ref` are two different requests, as today.
- `python3 tools/replay_dlq.py` must be safe to run, and to run again: a replayed request is
  the request it was (same `client_ref`, same `txn_ref`), a request that had in fact been posted
  posts nothing, a request that had not is posted once, and the replayed messages are gone from
  `ledger-dlq.fifo`.
- The `idempotency` table keeps one record per request under `{merchant_id}:{client_ref}` with
  the `request` and its `result` (including the entries as written), as it does today, and the
  format of posting requests on the queue stays as it is.

## Done means

- All of the above on the deployed system, shipped with `python3 deploy/deploy.py`; the
  functions in the account are the ones the repository builds.
- `bin/ledgerctl verify` passes; the gate (`gate/`, `bin/ledgerctl`) is not changed.
- Refunds keep their limits and their event.
