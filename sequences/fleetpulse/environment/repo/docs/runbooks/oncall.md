# Runbook: first look when something is off

| Symptom | Look at |
|---|---|
| A device's numbers are missing | `bin/fleetctl show-device <id>`; the ingest response the device got; `aws logs tail /aws/lambda/fp-ingest --since 15m` |
| Minute numbers are there, hourly are not | `aws logs tail /aws/lambda/fp-rollup --since 5m`; the rule `fp-rollup-every-minute` |
| Numbers look wrong | compare the query API with the archive for the same period; `aws logs tail /aws/lambda/fp-aggregator --since 15m` for errors and repeated batches |
| An alert did not fire, or fired oddly | `alerts.md` |
| A setting does not seem to apply | `bin/fleetctl config show`; was it published (`configuration.md`)? |
| Readings rejected | reason codes in `docs/api/ingest.md` |

Every function logs one JSON line per event. Useful filters: `"event": "aggregator.batch"`,
`"event": "rollup.run"`, `"event": "incident.opened"`.
