"""Hourly aggregations kept for each metric (the registry's `hour` list).

The literal copy of the registry that this function needs; `fleetctl verify` compares it with
contracts/metrics.yaml.
"""

HOUR = {
    "temperature_c": ("avg", "min", "max"),
    "energy_wh": ("sum",),
    "signal_dbm": ("avg", "min"),
    "rssi": ("avg", "min"),
}
