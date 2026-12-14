"""Tenant webhooks: the table `webhooks`, the queues `webhook-deliveries` and `webhook-dlq`, the function
mv-webhooks with its consumers (the `assets` stream and the delivery queue), and the tenant's routes,
which this component adds to the PortalAPI.

The deploy creates and attaches; it never announces or delivers anything itself, and it registers no
endpoint. See docs/adr/0019-webhooks.md and docs/runbooks/webhooks.md.
"""

import importlib.util
import json
import sys
from pathlib import Path

import support

ORDER = 75
FUNCTION = "mv-webhooks"
TABLE = "webhooks"
QUEUE = "webhook-deliveries"
DEAD_LETTERS = "webhook-dlq"
# Attempts per delivery before it becomes a dead letter (the function reads the same number).
MAX_ATTEMPTS = 8
# The function's timeout, and how long SQS hides a message while it is handled: six times as long,
# as Lambda advises for a queue it consumes.
TIMEOUT_SEC = 30
VISIBILITY_SEC = 6 * TIMEOUT_SEC
# Dead letters are kept ten days.
DEAD_LETTER_RETENTION_SEC = 10 * 86400
DELIVERY_BATCH = 5

# Added to the PortalAPI by deploy/components/portal_api.py, which deploys after this component.
PORTAL_ROUTES = [
    {"method": "POST", "path": "/webhooks", "function": FUNCTION},
    {"method": "GET", "path": "/webhooks", "function": FUNCTION},
    {"method": "GET", "path": "/webhooks/events", "function": FUNCTION},
    {"method": "GET", "path": "/webhooks/{id}", "function": FUNCTION},
    {"method": "PATCH", "path": "/webhooks/{id}", "function": FUNCTION},
    {"method": "DELETE", "path": "/webhooks/{id}", "function": FUNCTION},
    {"method": "POST", "path": "/webhooks/{id}/secret", "function": FUNCTION},
    {"method": "POST", "path": "/webhooks/{id}/test", "function": FUNCTION},
    {"method": "GET", "path": "/webhooks/{id}/deliveries", "function": FUNCTION},
]
PORTAL_REVISION = 1


def _assets_stream():
    """deploy/components/_assets_stream.py, loaded once by its path (it is not a component)."""
    name = "_assets_stream"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(f"{name}.py"))
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def queue_attributes(dead_letter_arn: str) -> dict:
    return {"VisibilityTimeout": str(VISIBILITY_SEC),
            "RedrivePolicy": json.dumps({"deadLetterTargetArn": dead_letter_arn, "maxReceiveCount": MAX_ATTEMPTS})}


def deploy():
    stream = _assets_stream()
    support.ensure_table(TABLE, "tenant_id", sort="entry", ttl="expires_at")
    _, dead_letter_arn, _ = support.ensure_queue(DEAD_LETTERS, {"MessageRetentionPeriod": str(DEAD_LETTER_RETENTION_SEC)})
    _, queue_arn, _ = support.ensure_queue(QUEUE, queue_attributes(dead_letter_arn))
    stream_arn = stream.ensure()
    role = support.ensure_function_role("mv-webhooks-role")
    support.ensure_function(
        FUNCTION, role_arn=role, runtime="python3.11", handler="handler.handler",
        code=support.package_service(support.REPO / "services" / "webhooks"),
        environment={"AWS_ENDPOINT_URL": support.FUNCTION_ENDPOINT, "DELIVERY_QUEUE": QUEUE,
                     "DEAD_LETTER_QUEUE": DEAD_LETTERS, "MAX_ATTEMPTS": str(MAX_ATTEMPTS)},
        timeout=TIMEOUT_SEC, memory=256)
    stream.ensure_consumer(FUNCTION, stream_arn)
    support.ensure_mapping(FUNCTION, queue_arn, batch_size=DELIVERY_BATCH, response_types=["ReportBatchItemFailures"])
