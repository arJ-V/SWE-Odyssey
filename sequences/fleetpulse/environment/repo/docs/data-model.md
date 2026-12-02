# Data model

All times are UTC. A timestamp is epoch seconds unless stated otherwise.

## devices

| Attribute | | |
|---|---|---|
| `device_id` | partition key | `dev-` followed by digits or lower-case letters, fixed width per batch of devices (`dev-0007`) |
| `model` | | one of the models in `config/models.yaml` |
| `site` | | `site-01` ... |
| `status` | | `active` (installed, has alarms) or `standby` (a registered spare) |
| `registered_at` | | ISO time |

## readings_1m: one item per device, minute and metric

| Attribute | | |
|---|---|---|
| `pk` | partition key | `<device_id>#<YYYY-MM-DD>` |
| `sk` | sort key | `<HH:MM>#<metric>` |
| `device_id`, `metric` | | |
| `minute_ts` | | start of the minute |
| `sum`, `count` | | over the readings of the minute; the average is `sum / count` |
| `min`, `max`, `last` | | present for metrics whose registry entry asks for them |
| `hw_<shard id>` | | one attribute per shard that fed the item (for example `hw_shardId-000000000001`): the sequence number of the last record of that shard applied to this item (`docs/adr/0005-idempotent-aggregation.md`) |
| `expires_at` | TTL | `minute_ts + minute_retention_sec` |
| `updated_at` | | |

Nothing else is stored in this table: no markers, no per-record items.

## readings_1h: one item per device, hour and metric

| Attribute | | |
|---|---|---|
| `pk` | partition key | `<device_id>#<YYYY-MM-DD>` |
| `sk` | sort key | `<HH>#<metric>` |
| `device_id`, `metric` | | |
| `hour_ts` | | start of the hour |
| `sum`, `count` | | over the minutes of the hour |
| `min`, `max`, `last` | | present for metrics whose registry entry asks for them |
| `minutes`, `rolled_at` | | how many minute items went in, and when |

## incidents: one item per incident

| Attribute | | |
|---|---|---|
| `alarm` | partition key | the alarm name, `fp-<rule>-<device_id>` |
| `incident_id` | sort key | |
| `rule`, `device_id` | | |
| `status` | | `open` or `closed` |
| `opened_at` | | the alarm's state-change time (ISO, as CloudWatch sends it) |
| `closed_at` | | set when the incident is closed |

## The archive: s3://fp-archive/raw/

Objects are written by the delivery stream `telemetry-archive` as
`raw/YYYY/MM/DD/HH/telemetry-archive-<time>-<id>`. An object holds stream records
(`common/stream.py`): `device_id`, `model`, `ts`, `metrics`, `received_at`.
See `docs/adr/0007-archive-layout.md`.

## Configuration: SSM under /fleetpulse/

| Parameter | |
|---|---|
| `/fleetpulse/config_version` | integer, bumped on every publish |
| `/fleetpulse/settings/<name>` | fleet-wide settings (`config/settings.yaml`) |
| `/fleetpulse/models/<model>/<name>` | per-model values (`config/models.yaml`) |
| `/fleetpulse/drill/stream` | the current stream drill (`docs/runbooks/fault-drills.md`) |
| `/fleetpulse/seed/marker` | written by the seed |
