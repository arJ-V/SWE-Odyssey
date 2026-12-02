# Runbook: configuration

Settings and per-model values are SSM parameters under `/fleetpulse/` (ADR 0004).

```sh
bin/fleetctl config show                      # everything
bin/fleetctl config show settings
bin/fleetctl config show models/tk-200
bin/fleetctl config publish settings/late_window_sec=600
bin/fleetctl config publish models/sn-3/enabled=false models/sn-3/report_interval_sec=300
```

- `publish` writes the values and bumps `/fleetpulse/config_version`; functions pick the change
  up within `config_ttl_sec` seconds. Names are relative to `/fleetpulse/`.
- `publish` refuses a name that does not exist. A new parameter belongs in `config/settings.yaml`
  or `config/models.yaml` first (`fleetctl deploy config` creates it); `--create` is for
  emergencies.
- `fleetctl deploy config` never overwrites a live value. To bring a parameter back to the
  repository's value, publish that value.

Current settings: `late_window_sec`, `max_future_sec`, `max_batch`, `minute_retention_sec`,
`config_ttl_sec`. Per model: `label`, `enabled`, `report_interval_sec`.
