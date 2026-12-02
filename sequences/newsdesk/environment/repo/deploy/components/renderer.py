"""Renderer: the site bucket and nd-renderer, fed by render-queue."""

import support
from common import config

ORDER = 30
ROLE = "nd-renderer-role"


def deploy() -> None:
    support.ensure_bucket(config.SITE_BUCKET)
    role_arn = support.ensure_role(ROLE, support.LAMBDA_TRUST, managed=[support.BASIC_EXECUTION],
                                   inline={"nd-renderer": support.role_policy(ROLE)})
    support.ensure_function(
        config.RENDERER_FUNCTION, role_arn=role_arn, runtime="python3.11", handler="handler.handler",
        code=support.package_service(support.REPO / "services" / "renderer"),
        environment=support.function_environment(), timeout=120, memory=256)
    queue_url = support.client("sqs").get_queue_url(QueueName="render-queue")["QueueUrl"]
    support.ensure_mapping(config.RENDERER_FUNCTION, support.queue_arn(queue_url), batch_size=10)
