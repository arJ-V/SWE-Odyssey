"""API release: publishes the current definitions of LedgerAPI, AdminAPI and MerchantAPI to their prod stages."""

from support import deploy_stage, log, rest_api_id, stage_url

ORDER = 95

APIS = ["LedgerAPI", "AdminAPI", "MerchantAPI"]
STAGE = "prod"


def deploy() -> None:
    for api in APIS:
        api_id = rest_api_id(api)
        if api_id is None:
            raise RuntimeError(f"{api} does not exist yet; deploy the component that defines it first")
        deployment = deploy_stage(api_id, STAGE)
        log(f"released {api} to {STAGE} (deployment {deployment}): {stage_url(api_id, STAGE, '/')}")
