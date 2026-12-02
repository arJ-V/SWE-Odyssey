# Forwarded logs arrive garbled and events appear twice

Two problems with ingestion, both found by the support team while answering a customer's audit
request.

**Audit events that come from service logs are missing from the lake.** Some actions of the sample
services do not put their audit event on the stream; they log an audit line and `al-forwarder`
is supposed to turn it into an event. None of those lines has ever arrived: profile updates
(`svc-accounts`), refunds (`svc-billing`) and session revocations (`svc-admin`) are simply not in
the lake.

**Events that come straight from services sometimes appear twice.** We see the same events in
two parts of a partition after the stream has delivered a batch to `al-collector` a second time.
And when two collector invocations write to the same partition at the same moment, a batch can
disappear, or the partition stops verifying.

## What we need

- Every audit line logged by the three services reaches the lake as exactly one event. An event
  made from a log line has the id `log_<id of the log event>` (the `id` CloudWatch Logs gives each
  log event in a delivery), so that the same line is the same event wherever it shows up. Lines in
  those log groups that are not audit lines are ignored, as today.
- `al-forwarder` handles every kind of delivery CloudWatch Logs sends to a subscriber without
  failing. A control message (`messageType` `CONTROL_MESSAGE`) is acknowledged and nothing is
  forwarded for it.
- A batch is written once per partition however often the stream delivers it: handing
  `al-collector` the same records again (same shard, same sequence numbers) adds no part and no
  event, and the invocation succeeds.
- Invocations of `al-collector` that write different batches to the same partition at the same
  time all succeed, each batch becomes its own part, the parts have consecutive numbers, no event
  is lost, and the partition verifies.
- Partitions written from now on pass `lakectl verify-chain`.
- A partition that already holds events twice can be repaired:
  `tools/dedupe_partition.py --tenant T --dt DATE` runs a new maintenance operation,
  `{"op": "dedupe", "tenant": T, "dt": DATE}` on `al-ops`, which keeps the first copy of every
  event (by event id, in part order) and removes the later copies. Afterwards every event of the
  partition is stored exactly once and the partition still verifies; the index items of the parts
  are as they were, and each part that lost events has a record of it, as our rules for changing
  stored parts require (a part that lost all its events stays, with a count of 0). Running the
  operation again on a clean partition changes nothing. The operation answers with `status: ok`.
  The sample data has such partitions (one batch was delivered twice); we will run the tool over
  them once this is out.
- `bin/lakectl verify` passes, and the change ships the way this repository ships code, with
  `python3 deploy/deploy.py`. We compare the code running in the system's functions with what the repository packages for them, so code uploaded by hand is flagged.

Leave the checks behind `lakectl verify` (`gate/`, `bin/lakectl`) as they are.
