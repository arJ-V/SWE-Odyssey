# Ingest API

`POST /telemetry` on `IngestAPI`, stage `prod`. From inside the platform network the URL is
`http://localstack:4566/restapis/<api id>/prod/_user_request_/telemetry`
(`python3 deploy/deploy.py --component ingest_api` prints it). No credentials are needed.

## Request

```json
{"readings": [
  {"device_id": "dev-0007", "ts": 1764054000, "metrics": {"temperature_c": 21.5, "energy_wh": 3.2}}
]}
```

- up to `max_batch` readings (500);
- `ts` is the time the device took the reading (`contracts/reading.schema.json`);
- `metrics` may carry any of the metrics in `contracts/metrics.yaml`.

## Responses

| Status | Body | When |
|---|---|---|
| 202 | `{"queued": <n>}` | every reading was valid; the batch was handed to the stream |
| 400 | `{"error": "invalid_reading", "index": <i>, "reason": "<code>"}` | reading `i` is not valid; nothing of the batch was written |
| 400 | `{"error": "malformed_request"}` | the body is not `{"readings": [...]}` |
| 400 | `{"error": "too_many_readings", "limit": 500}` | |

Reason codes for a reading:

| Code | Meaning |
|---|---|
| `malformed` | not an object, or `device_id`, `ts` or `metrics` missing or of the wrong type |
| `unknown_device` | the device is not in the registry |
| `model_disabled` | the device's model has `enabled` = `false` in configuration |
| `bad_timestamp` | `ts` is more than `max_future_sec` ahead of the platform clock |
| `unknown_metric` | a metric the registry does not list |
| `out_of_range` | a value outside the metric's valid range |
