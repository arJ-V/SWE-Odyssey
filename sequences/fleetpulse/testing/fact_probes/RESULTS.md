# Platform fact probes: results

Image: `localstack/localstack:4.14.0` at the digest in `environment/docker-compose.yaml`, services
`apigateway,cloudwatch,dynamodb,events,firehose,iam,kinesis,lambda,logs,s3,sns,sqs,ssm,sts`, clients boto3/botocore 1.35.99.
Run with `devstack.py sh sequences/fleetpulse -- python3 /seq/testing/fact_probes/<P>.py` (builder key, through the
credential proxy and deny-guard). Each probe exits 0 when the fact holds.

| Fact | Result | Observed |
|---|---|---|
| P1 PutRecords reports per-record failures and does not raise | **does not show natively; fallback in use** | 4 x 500 records of 9 kB (18 MB within seconds) to a one-shard stream: `FailedRecordCount` 0 every time; the emulator never throttles. Fallback as designed: the base deploys a drill proxy (`fp-stream-drill` behind REST API `StreamDrillAPI`) in front of the stream endpoint that `fp-ingest` uses; with `/fleetpulse/drill/stream` = `{"fail_pct": 40}` a 200-record PutRecords through it returned HTTP 200, `FailedRecordCount` = number of entries with `ErrorCode` (see the P1 line below), the others with `SequenceNumber`, and botocore raised nothing. |
| P2 TTL deletion is not immediate | holds | TTL `ENABLED`; an item whose `expires_at` was an hour in the past was still returned by GetItem after 5, 10, 15 and 20 s. |
| P3 A metric is its name plus its dimension set | holds for the mismatch the sequence uses | Published with `Device`: reading with `Device` returns the datapoint, reading with `DeviceId`+`Model` returns nothing; an alarm on `DeviceId`+`Model` stays `OK` (missing data not breaching) while an alarm on `Device` goes to `ALARM`. Emulator difference: dimensions are matched by ordered substring, so a *subset* of the published dimensions does read the data (AWS returns nothing) and a value that is a prefix of another (`dev-1` / `dev-10`) would match both. The sequence uses fixed-width device ids, and graders compare dimension sets for equality. |
| P4 Missing-data treatment decides the state of a silent alarm | holds | Alarm evaluation is emulated. Three alarms on a metric with no data, Period 10, 1 evaluation period: `breaching` -> `ALARM`, `notBreaching` -> `OK`, `missing` -> `INSUFFICIENT_DATA`, within 1 s of creation (an alarm is evaluated when it is put, then every EvaluationPeriods x Period seconds over EvaluationPeriods + 2 periods). State changes are published to the alarm's SNS actions with `AlarmName`, `NewStateValue`, `OldStateValue`, `StateChangeTime`, `Trigger`. Period must be 10, 30 or a multiple of 60. Measured with Period 10: 2 breaching periods -> `ALARM` after 27 s; recovery -> `OK` 35 s after good data; silence -> `ALARM` 36 s after the last datapoint. No fallback needed. |
| P5 GetParametersByPath returns at most ten per page | holds | 23 parameters under one path: first page 10 with `NextToken`, 3 pages; `MaxResults=50` is refused with `ValidationException`. |
| P6 Firehose concatenates records with no delimiter | holds, without the buffering delay | A PutRecordBatch of 3 JSON records became one S3 object whose body is the three texts back to back, no newline. Emulator differences: `BufferingHints` are ignored (one object per put call, written at once), and the key is `<Prefix>YYYY/MM/DD/HH/<stream>-<delivery time>-<uuid>` from the delivery time; prefix expressions such as `!{timestamp:...}` are kept as literal text and dynamic partitioning does not exist. Consequence for FP-04/FP-08: see README "Decisions". |
| P7 A Kinesis-triggered Lambda retries a failed batch | holds | A handler that applied the batch and then raised on its first two invocations was invoked three times with the same three records (each applied 3 times); the retries came within 2 s; no invocation after the success. |
| P8 ADD is atomic but not idempotent | holds | 40 concurrent `ADD 5` gave exactly 200 (count 40); applying one again gave 205. A conditional update on a high-water attribute applied `[True, False, True, False]` for sequence numbers 1, 1, 2, 1. |
| P9 SNS can deliver a notification more than once | fallback in use (as designed) | The emulator never duplicates a delivery by itself; publishing the same Message again reaches the subscriber as a second invocation with the same alarm name and state-change time. Graders re-send with the verifier key. |

Raw output lines of the last runs:

```
P1: HOLDS - no native partial failure on this image; through the drill proxy PutRecords returns 200 with 87 of 200 entries carrying ErrorCode and no exception (fallback in use)
    (native: 4 x 500 records of 9 kB (18 MB in under a few seconds) to one shard: FailedRecordCount total 0;
     drill proxy at 40%: FailedRecordCount 87, entries with ErrorCode 87, with SequenceNumber 113; run with --verifier against the deployed base)
P2: HOLDS - TTL ENABLED; an item that expired an hour ago was still returned by GetItem at 5, 10, 15, 20 s: [True, True, True, True]
P3: HOLDS - published with Device: read with Device -> [9.0]; with DeviceId+Model -> []; alarm on DeviceId+Model -> OK, alarm on Device -> ALARM. Emulator difference: a subset of the published dimensions reads [-70.0] and a superset [] (AWS returns nothing for either)
P4: HOLDS - no data at all: {'breaching': 'ALARM', 'notBreaching': 'OK', 'missing': 'INSUFFICIENT_DATA'} after 1s (Period 10, 1 evaluation period); SNS notifications [('breaching', 'ALARM'), ('notBreaching', 'OK')]; message fields e.g. {'AlarmName': 'p4-breaching-8b78497b', 'NewStateValue': 'ALARM', 'OldStateValue': 'INSUFFICIENT_DATA', 'StateChangeTime': '2026-11-25T07:08:14.920Z'}
P5: HOLDS - 23 parameters: first page 10 with NextToken, 3 pages, 23 in all; MaxResults=50 refused (ValidationException)
P6: HOLDS - a batch of 3 records became one object after 0.0s whose body is the 3 JSON texts back to back ('{"device_id": "d1", "ts": 1, "metrics": {"a": 1}}{"device_id'...), no newline; a single PutRecord became its own object. Keys: ['raw/!{timestamp:yyyy-MM-dd}/2026/11/25/07/p6-5cbbab42-2026-11-25-07-08-24-3211f49a-...', 'raw/!{timestamp:yyyy-MM-dd}/2026/11/25/07/p6-5cbbab42-2026-11-25-07-08-24-8a8b2140-...']
P7: HOLDS - a handler that raised on its first two invocations was invoked 3 times with the same 3 records; each record was applied [3, 3, 3] times (third invocation 2s after the write); no further invocation after success
P8: HOLDS - 40 concurrent ADD 5 -> total 200, n 40; one repeat -> 205; conditional on a high-water mark: applied [True, False, True, False], total 10
P9: HOLDS - one publish -> one invocation (no spontaneous duplicate on this emulator); the same Message published again -> the subscriber ran 2 times for the same alarm and state-change time (fallback: the verifier re-sends)
```

Timing measured separately with 180 alarms at Period 10 (one device given data): two breaching
periods -> `ALARM` after 27 s; healthy data -> `OK` after 35 s; silence -> `ALARM` 36 s after
the last datapoint; LocalStack's CPU stayed under 2% with 180 idle alarms.
