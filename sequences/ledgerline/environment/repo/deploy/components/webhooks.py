"""Webhooks: ll-webhooks on ledger-bus, its retry schedule, and the webhook_endpoints and
webhook_deliveries tables (docs/api-webhooks.md).

The events rule matches exactly the detail-types contracts/webhooks/topics.yaml makes topics from,
read when this component deploys: a topic added to the contract reaches merchants once this
component is deployed again. The function packages its own directory with common/ and contracts/,
as every function does.
"""

import json
import sys

from support import (BASIC_EXECUTION, FUNCTION_ENDPOINT, LAMBDA_TRUST, REPO, ensure_function, ensure_role, ensure_rule,
                     ensure_table, log, package_service, role_policy)

ORDER = 82

FUNCTION = "ll-webhooks"
ROLE = "ll-webhooks-role"
EVENTS_RULE = "ll-webhooks-events"
RETRY_RULE = "ll-webhooks-retry"
RETRY_SCHEDULE = "rate(5 minutes)"
ENDPOINTS_TABLE = "webhook_endpoints"
DELIVERIES_TABLE = "webhook_deliveries"


def _detail_types() -> list[str]:
    if str(REPO) not in sys.path:
        sys.path.insert(0, str(REPO))
    from common import registry
    topics = registry.load_yaml("webhooks/topics.yaml").get("topics") or {}
    return sorted({definition["event"] for definition in topics.values()})


def deploy() -> None:
    ensure_table(ENDPOINTS_TABLE, "endpoint_id", indexes=[{"name": "by_merchant", "key": "merchant_id", "sort": "created_at"}])
    ensure_table(DELIVERIES_TABLE, "delivery_id", ttl="expires_at", indexes=[
        {"name": "by_endpoint", "key": "endpoint_id", "sort": "created_at"},
        {"name": "by_state", "key": "state", "sort": "next_attempt_at"}])
    role_arn = ensure_role(ROLE, LAMBDA_TRUST, managed=[BASIC_EXECUTION], inline=role_policy(ROLE))
    function_arn = ensure_function(FUNCTION, role_arn=role_arn, runtime="python3.11", handler="handler.lambda_handler",
                                   code=package_service(REPO / "services" / "webhooks"),
                                   environment={"AWS_ENDPOINT_URL": FUNCTION_ENDPOINT}, timeout=60, memory=256)
    detail_types = _detail_types()
    ensure_rule(EVENTS_RULE, bus="ledger-bus", pattern={"source": ["ledgerline"], "detail-type": detail_types},
                targets=[{"Id": "webhooks", "Arn": function_arn}])
    ensure_rule(RETRY_RULE, schedule=RETRY_SCHEDULE, targets=[{"Id": "webhooks-retry", "Arn": function_arn,
                                                               "Input": json.dumps({"retry_due": True})}])
    log(f"webhooks ready: {FUNCTION} ({EVENTS_RULE}: {', '.join(detail_types)}; {RETRY_RULE}); "
        f"tables {ENDPOINTS_TABLE}, {DELIVERIES_TABLE}")
