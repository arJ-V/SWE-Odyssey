# Query API

`GET /devices/{id}/readings` on `QueryAPI`, stage `prod`. From inside the platform network:
`http://localstack:4566/restapis/<api id>/prod/_user_request_/devices/<id>/readings`.
No credentials are needed.

## Parameters

| Parameter | | |
|---|---|---|
| `metric` | required | one of the metrics below |
| `agg` | required | an aggregation the metric keeps at the requested resolution |
| `res` | optional | `1m` (default) or `1h` |
| `from`, `to` | optional | epoch seconds; a bucket is returned when `from <= t < to`. Default: the last hour for `1m`, the last 48 hours for `1h`. At most 6 hours for `1m` and 8 days for `1h`. |

## Metrics

| Metric | Unit | Per minute (`res=1m`) | Per hour (`res=1h`) | Status |
|---|---|---|---|---|
| `temperature_c` | C | avg, min, max | avg, min, max | active |
| `energy_wh` | Wh | sum | sum | active |
| `signal_dbm` | dBm | avg, min | avg, min | active |
| `rssi` | dBm | avg, min | avg, min | active |

A retired metric keeps its row with status `retired`, `-` in the per-minute column, and the
hourly aggregations that stay readable; its responses carry `"retired": true`.

## Response

```json
{"device_id": "dev-0007", "metric": "temperature_c", "agg": "avg", "res": "1m",
 "from": 1764050400, "to": 1764054001,
 "points": [{"t": 1764053940, "value": 21.4}, {"t": 1764054000, "value": 21.5}]}
```

`t` is the start of the bucket. Points are ordered oldest first; a bucket without readings has
no point.

| Status | Body |
|---|---|
| 400 | `{"error": "unknown_metric"}`, `{"error": "unsupported_aggregation", "supported": [...]}`, `{"error": "unsupported_resolution"}`, `{"error": "bad_range"}`, `{"error": "range_too_large"}` |
| 404 | `{"error": "unknown_device"}` |
