"""Query: fp-query behind QueryAPI (GET /devices/{id}/readings, stage prod)."""

import support

ORDER = 70
API = "QueryAPI"


def deploy() -> None:
    support.deploy_service("fp-query", "query")
    api_id = support.ensure_rest_api(API, [{"method": "GET", "path": "/devices/{id}/readings", "function": "fp-query"}])
    support.deploy_stage(api_id, "prod")
    support.log(f"query: GET {support.stage_url(api_id, 'prod', '/devices/{id}/readings')}")
