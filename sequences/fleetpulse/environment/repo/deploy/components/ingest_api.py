"""Ingest: fp-ingest behind IngestAPI (POST /telemetry, stage prod)."""

import support

ORDER = 60
API = "IngestAPI"


def deploy() -> None:
    environment = {}
    drill_api = support.rest_api_id("StreamDrillAPI")
    if drill_api:
        # Pre-production writes to the stream through the drill proxy (docs/runbooks/fault-drills.md).
        environment["STREAM_ENDPOINT_URL"] = support.stage_url(drill_api, "prod", "/")
    support.deploy_service("fp-ingest", "ingest", environment=environment)
    api_id = support.ensure_rest_api(API, [{"method": "POST", "path": "/telemetry", "function": "fp-ingest"}])
    support.deploy_stage(api_id, "prod")
    support.log(f"ingest: POST {support.stage_url(api_id, 'prod', '/telemetry')}")
