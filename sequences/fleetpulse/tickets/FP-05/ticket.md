# Thresholds and valid ranges per device model, changeable without a deploy

One low-battery threshold does not fit the fleet: a gateway on mains with a backup battery is in
trouble at 30%, a meter runs fine down to 10%. The same goes for valid ranges: the cold-chain
sensor legitimately reports -60 C, which ingest rejects today. Operations want to set these
values per device model and change them themselves, with `fleetctl config publish`, without
asking for a deploy.

## What we need

**Per-model configuration.** For every model in `config/models.yaml` (all twelve), in SSM under
`/fleetpulse/models/<model>/` and in the file that seeds it:

- `thresholds/low_battery_pct`: 30 for the gateways (`gw-*`), 10 for the meters (`mt-*`), 15 for
  the sensors (`sn-*`), 20 for the trackers (`tk-*`);
- `ranges/<metric>/min` and `ranges/<metric>/max` for every metric in the registry. They start
  as the registry's range, with two exceptions: `sn-3` has `temperature_c` -80 to 60, and `mt-9`
  has `energy_wh` 0 to 20000.

In `config/models.yaml` these are nested keys (`thresholds: {low_battery_pct: 30}`,
`ranges: {temperature_c: {min: -40, max: 125}, ...}`).

**Ingest** validates a reading against the ranges of the device's model. The registry's range
stays as the default for a model that has no value. After a publish (the parameter written and
`/fleetpulse/config_version` bumped, which is what `fleetctl config publish` does), ingest
applies the new range within 30 seconds, for every metric and every model. Reason code and
response stay as they are.

**Alerts.** A rule refers to a threshold by name: `alerts/low-battery.yaml` gets
`threshold_ref: low_battery_pct` instead of its fixed `threshold` (a rule has exactly one of the
two; fixed thresholds stay possible), and names no models or values itself. Compiling the
alerts gives each device's alarm the value of its model. After a threshold is published,
`fleetctl deploy alerts` (`deploy.py --component alerts`) updates the alarms concerned and
nothing else: no alarm is added or removed, and the other alarms keep their thresholds.

**Verify.** A new rule module `gate/rules/h2_threshold_refs.py` with id `H2-threshold-refs`
fails for an alert rule that does not have exactly one of `threshold` and `threshold_ref`, and
for a `threshold_ref` that some model in `config/models.yaml` does not define as a number under
`thresholds` (the finding names the rule file). The existing gate files and `bin/fleetctl` stay
as they are.

## Constraints

- `bin/fleetctl verify` must pass.
- Ship it through `deploy/`. Our checks compare the code each function runs with what the
  repository packages for it, for every function. They also run `bin/fleetctl config publish`
  and `deploy.py --component alerts` from a copy of your repository.
