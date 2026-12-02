"""The telemetry stream (Kinesis `telemetry`) and the drill proxy in front of it (StreamDrillAPI)."""

import json

import support

ORDER = 20
STREAM = "telemetry"
DRILL_API = "StreamDrillAPI"
DRILL_PARAMETER = "/fleetpulse/drill/stream"


def deploy() -> None:
    support.ensure_stream(STREAM, shards=2)
    support.ensure_parameter(DRILL_PARAMETER, json.dumps({"fail_pct": 0}))
    support.deploy_service("fp-stream-drill", "stream_drill")
    api_id = support.ensure_rest_api(DRILL_API, [{"method": "POST", "path": "/", "function": "fp-stream-drill"}])
    support.deploy_stage(api_id, "prod")
