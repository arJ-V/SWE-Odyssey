"""Metrics that ingest accepts and the valid range of each (unit as in contracts/metrics.yaml).

Functions carry no YAML parser, so each one keeps the part of the metric registry it needs as a
literal table. `fleetctl verify` compares every such table with contracts/metrics.yaml.
"""

RANGES = {
    "temperature_c": (-40, 125),
    "energy_wh": (0, 5000),
    "signal_dbm": (-120, 0),
    "rssi": (-120, 0),
}
