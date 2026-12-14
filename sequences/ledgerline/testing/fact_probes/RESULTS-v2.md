# Platform facts of version 2 (P8-P11), odyssey-build-5, 2026-12-06

| Fact | Holds? | Observed |
|---|---|---|
| P8: ready hooks run at every LocalStack start and `/_localstack/init/ready` reports them | holds | `10-production.sh` reported `SUCCESSFUL` after every `docker restart` (first runs of the probe image and every devstack reset). A `.py` hook is executed in-process without `__name__ == "__main__"` (it did nothing): the hook is a shell script that runs `restore.py` with LocalStack's Python |
| P9: restore time of the full world | holds, inside the design's budget | 65,907 items in 16.5-16.7 s, tables 2 s, other resources 5.5-6.4 s, hook total 24-25 s; restart to init-ready 32-33 s; devstack reset (restart, hook, proxy, key) 35-39 s. Requires `DYNAMODB_IN_MEMORY=1` (baked into the image): without it, more than five minutes. Ten cold resets: see below |
| P10: DynamoDB Query returns at most 1 MB per page in LocalStack | holds | the live base reconciler (one Query, no pagination) reports tidewater-main.pending short: entries_sum 121,501 against a balance of 145,381 (5,135 entries, about 1.6 MB) |
| P11: a FIFO DLQ restored with group ids redrives | holds | release step 0018 (LL-02's reference) replayed the 37 restored dead letters through `tools/replay_dlq.py`; all handled in 10.3 s, the queue empty |

## Ten cold resets (ruling 7)

`devstack.py reset sequences/ledgerline` ten times in a row on odyssey-build-5 (LocalStack restart,
the production restore hook, proxy and deny-guard restart, a new builder key), 2026-12-06:
39.7, 37.9, 37.5, 37.3, 38.0, 38.0, 39.3, 37.4, 39.9, 37.6 s. All ten succeeded, every hook
`SUCCESSFUL`, no readiness flake; within the 60 s reset budget. The atlas agent reset was not yet
available on atlas when this ran; the same restore path (a LocalStack restart) is what it will run.
