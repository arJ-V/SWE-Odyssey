# Runbook: replaying stream records

Lambda delivers a batch of stream records to `fp-aggregator` again when an invocation fails or
times out. To see what a redelivery does without waiting for a failure, deliver a device's
records again by hand:

```sh
tools/send_readings.py --device dev-t001 --metric energy_wh=2.5 --count 20
tools/replay_batch.py --device dev-t001 --last 20              # the same 20 records, once more
tools/replay_batch.py --device dev-t001 --last 20 --first-only 8   # as if an attempt had stopped after 8
bin/fleetctl show-device dev-t001
```

The tool reads the records back from the stream and invokes `fp-aggregator` with them: same
shard, same sequence numbers, same arrival times, a new invocation. Use a test device
(`operator-tools.md`); a replay changes real aggregates.

`fp-rollup` can be run by hand the same way (`aws lambda invoke --function-name fp-rollup out.json`);
it also runs every minute.
