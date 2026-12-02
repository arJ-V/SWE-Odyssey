"""The claims API: cf-intake behind the REST API ClaimsAPI, stage prod."""

import support

ORDER = 20

ROUTES = [
    {"method": "POST", "path": "/claims", "function": "cf-intake"},
    {"method": "GET", "path": "/claims/{id}", "function": "cf-intake"},
]


def deploy() -> None:
    support.service_function("cf-intake", "intake", timeout=20)
    api_id = support.ensure_rest_api("ClaimsAPI", ROUTES)
    support.deploy_stage(api_id, "prod")
    support.log(f"ClaimsAPI ready at {support.stage_url(api_id, 'prod', '/claims')}")
