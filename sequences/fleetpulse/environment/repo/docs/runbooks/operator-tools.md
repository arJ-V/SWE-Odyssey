# Runbook: operator tools

Tools live in `tools/` and follow ADR 0006: they call an API or invoke a function; they never
write to a table, the stream or the archive themselves.

| Tool | What it does |
|---|---|
| `tools/send_readings.py` | Posts readings to `POST /telemetry`, built from `--device`/`--metric` or read from `--file`. `--age` sends readings taken in the past. Prints status and response body per request. |
| `tools/seed.py` | Invokes `fp-seeder` to write the seed data (`seed-data.md`). |
| `tools/register_device.py` | Adds a device to the registry through `fp-seeder`. |
| `tools/stream_drill.py` | Starts, stops or shows a stream throttling drill (`fault-drills.md`). |
| `tools/replay_batch.py` | Delivers a device's records from the stream to `fp-aggregator` again (`replay.md`). |

Looking at data needs no tool: the deploy identity can read every table, the stream, the
archive and the logs.

```sh
bin/fleetctl show-device dev-0007
aws dynamodb query --table-name readings_1m --key-condition-expression 'pk = :p' \
    --expression-attribute-values '{":p": {"S": "dev-0007#2026-03-09"}}' --max-items 5
aws s3 ls s3://fp-archive/raw/ --recursive | tail
```

## Registering a test device

```sh
tools/register_device.py dev-t001 --model tk-200 --site site-03      # a standby unit: no alarms
tools/send_readings.py --device dev-t001 --metric temperature_c=21.5 --count 3
curl -s "$QUERY_URL/devices/dev-t001/readings?metric=temperature_c&agg=avg"
bin/fleetctl deploy alerts          # only for a device registered with --status active
```
