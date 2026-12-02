"""The query API: Lambda `al-query` behind REST API `QueryAPI`, stage `prod` (GET /events)."""

import support

ORDER = 50
API = "QueryAPI"
STAGE = "prod"
ROUTES = [{"method": "GET", "path": "/events", "function": "al-query"}]


def deploy() -> None:
    support.deploy_service("query")
    api_id = support.ensure_rest_api(API, ROUTES)
    support.deploy_stage(api_id, STAGE)
    support.log(f"{API} is at {support.stage_url(api_id, STAGE, '/events')}")
