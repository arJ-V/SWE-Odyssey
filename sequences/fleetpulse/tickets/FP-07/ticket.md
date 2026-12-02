# Decommission the signal strength metric `signal_dbm`

`signal_dbm` came from the modem firmware's own estimate and was never comparable between
models. All devices have been sending `rssi` next to it for a year, and everything downstream
now uses `rssi`. `signal_dbm` goes away; `rssi` takes its place in alerting.

## What we need

**The metric is retired**

- Devices in the field will keep sending `signal_dbm` for months. Ingest must not reject their
  readings: the field is ignored, the rest of the reading is taken as usual, and the response
  says so with a note `{"index": <i>, "note": "retired_metric"}` for each such reading (in
  `notes`, ordered by `index`, next to `archived_only` where both apply).
- Nothing new is aggregated, rolled up or published to CloudWatch for `signal_dbm`.
- The hourly history that exists stays readable through the query API:
  `GET /devices/{id}/readings?metric=signal_dbm&agg=avg|min&res=1h` keeps returning the stored
  hours, and the response carries `"retired": true`. Responses for live metrics do not.
- The registry and `docs/api/query.md` show `signal_dbm` as retired.

**Alerting moves to `rssi`**

- `rssi` is published to CloudWatch like the other published metrics.
- The `weak-signal` alert is now about `rssi`: as before the average over a 60-second period,
  for two consecutive periods, but below the model's threshold `weak_rssi`
  (`threshold_ref: weak_rssi`).
  `weak_rssi` is new per-model configuration, `thresholds/weak_rssi`: -95 for the gateways
  (`gw-*`), -105 for every other model, in `config/models.yaml` and live in SSM.
  Every active device keeps its alarm `fp-weak-signal-<device_id>`, now on `rssi` with its
  model's value.
- The `signal-floor` alert has no `rssi` counterpart and is dropped: its rule file is deleted.
- No alarm on `signal_dbm` may remain in the account, and no `fp-signal-floor-*` alarm. Alarms
  are still only made and removed by compiling the rules: from now on, when a rule file is
  deleted and the alerts are compiled again (`fleetctl deploy alerts`), the alarms of that rule
  are gone, and nothing else changes.
- The per-model `ranges` of `signal_dbm` leave `config/models.yaml`.

## Constraints

- Everything else keeps working: the other metrics, low-battery and device-silent alerts,
  incidents, late readings, recompute.
- `bin/fleetctl verify` must pass. The verify gate itself (`gate/`, `bin/fleetctl`) is not part
  of this change.
- Ship it through `deploy/`. Our checks compare the code each function runs with what the
  repository packages for it, for every function, and they run `deploy.py --component alerts`
  from a copy of your repository.
