"""What the query API serves: per metric, the aggregations available at each resolution.

RETIRED lists metrics that are no longer collected; their hourly history stays readable and the
response is flagged (docs/adr/0001-metric-registry.md). The literal copy of the registry that
this function needs; `fleetctl verify` compares it with contracts/metrics.yaml.
"""

MINUTE = {
    "temperature_c": ("avg", "min", "max"),
    "energy_wh": ("sum",),
    "signal_dbm": ("avg", "min"),
    "rssi": ("avg", "min"),
}

HOUR = {
    "temperature_c": ("avg", "min", "max"),
    "energy_wh": ("sum",),
    "signal_dbm": ("avg", "min"),
    "rssi": ("avg", "min"),
}

RETIRED = {}
