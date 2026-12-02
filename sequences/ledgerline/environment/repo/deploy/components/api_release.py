"""API release: publishes LedgerAPI's current definition to the prod stage."""

from support import deploy_stage, log, rest_api_id, stage_url

ORDER = 95

API = "LedgerAPI"
STAGE = "prod"


def deploy() -> None:
    api_id = rest_api_id(API)
    if api_id is None:
        raise RuntimeError(f"{API} does not exist yet; deploy the payments_api component first")
    deployment = deploy_stage(api_id, STAGE)
    log(f"released {API} to {STAGE} (deployment {deployment}): {stage_url(api_id, STAGE, '/')}")
