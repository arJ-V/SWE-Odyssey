"""Per-minute aggregations kept for each metric, and the metrics published to CloudWatch.

The literal copy of the registry that this function needs; `fleetctl verify` compares it with
contracts/metrics.yaml.
"""

MINUTE = {
    "temperature_c": ("avg", "min", "max"),
    "energy_wh": ("sum",),
    "signal_dbm": ("avg", "min"),
    "rssi": ("avg", "min"),
}

PUBLISHED = ("signal_dbm",)
