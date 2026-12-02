# Runbook: stream throttling drills

`fp-ingest` writes to the stream through the drill proxy (ADR 0008). A drill makes the proxy
answer `PutRecords` like a throttled stream for a share of the records of every call.

```sh
tools/stream_drill.py --fail-pct 30 --seconds 120
tools/send_readings.py --device dev-t001 --metric energy_wh=1 --count 200
tools/stream_drill.py --off
tools/stream_drill.py --show
```

- The drill is the parameter `/fleetpulse/drill/stream`: `{"fail_pct": 30, "until": <epoch>}`.
  It ends by itself at `until`.
- `--fail-pct 100` is a stream that accepts nothing.
- Failed records are not on the stream. Compare what was sent with what was aggregated
  (`bin/fleetctl show-device`, or the query API) and with the archive.
- Always switch a drill off when you are done; other people share the account.
