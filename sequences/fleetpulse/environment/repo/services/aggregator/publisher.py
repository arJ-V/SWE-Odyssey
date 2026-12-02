"""Publishes the registry's CloudWatch metrics: one datapoint per reading and published metric,
namespace FleetPulse. Alert rules (alerts/) alarm on these."""

from __future__ import annotations

from common import aws
from metrics_table import PUBLISHED

NAMESPACE = "FleetPulse"
_CHUNK = 150


def dimensions(reading: dict) -> list[dict]:
    return [{"Name": "Device", "Value": reading["device_id"]}]


def datapoints(reading: dict) -> list[dict]:
    return [{"MetricName": metric, "Dimensions": dimensions(reading), "Value": float(reading["metrics"][metric])}
            for metric in PUBLISHED if metric in reading.get("metrics", {})]


def flush(points: list[dict]) -> None:
    for start in range(0, len(points), _CHUNK):
        aws.client("cloudwatch").put_metric_data(Namespace=NAMESPACE, MetricData=points[start:start + _CHUNK])
