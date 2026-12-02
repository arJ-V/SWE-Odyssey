"""fp-query: GET /devices/{id}/readings on QueryAPI.

    ?metric=temperature_c&agg=avg&res=1m|1h[&from=<epoch>&to=<epoch>]

Contract: docs/api/query.md
"""

from __future__ import annotations

import series
from common import devices, http, keys, timeutil
from metrics_table import HOUR, MINUTE, RETIRED

RESOLUTIONS = {
    "1m": {"table": keys.MINUTE_TABLE, "stamp": "minute_ts", "served": MINUTE, "default_span": 3600, "max_span": 6 * 3600},
    "1h": {"table": keys.HOUR_TABLE, "stamp": "hour_ts", "served": HOUR, "default_span": 48 * 3600, "max_span": 8 * 86400},
}


def _int(text, default: int) -> int | None:
    if text is None:
        return default
    try:
        return int(float(text))
    except ValueError:
        return None


def handler(event, context):
    device_id = (event.get("pathParameters") or {}).get("id")
    params = event.get("queryStringParameters") or {}
    metric, aggregation, resolution = params.get("metric"), params.get("agg"), params.get("res", "1m")
    if resolution not in RESOLUTIONS:
        return http.response(400, {"error": "unsupported_resolution", "supported": sorted(RESOLUTIONS)})
    spec = RESOLUTIONS[resolution]
    retired = metric in RETIRED
    if retired:
        supported = RETIRED[metric] if resolution == "1h" else ()
    elif metric in spec["served"]:
        supported = spec["served"][metric]
    else:
        return http.response(400, {"error": "unknown_metric", "metric": metric})
    if aggregation not in supported:
        return http.response(400, {"error": "unsupported_aggregation", "metric": metric, "supported": list(supported)})
    if devices.get(device_id) is None:
        return http.response(404, {"error": "unknown_device", "device_id": device_id})

    end = _int(params.get("to"), timeutil.now() + 1)
    start = _int(params.get("from"), (end or 0) - spec["default_span"])
    if end is None or start is None or start >= end:
        return http.response(400, {"error": "bad_range"})
    if end - start > spec["max_span"]:
        return http.response(400, {"error": "range_too_large", "max_seconds": spec["max_span"]})

    body = {"device_id": device_id, "metric": metric, "agg": aggregation, "res": resolution, "from": start, "to": end,
            "points": series.points(spec["table"], spec["stamp"], device_id, metric, aggregation, start, end)}
    if retired:
        body["retired"] = True
    return http.response(200, body)
