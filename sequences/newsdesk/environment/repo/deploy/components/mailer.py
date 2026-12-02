"""Mailer: subscribers, digest state, the SES sender and nd-mailer, fed by newsletter-queue."""

import support
from common import config

ORDER = 50
ROLE = "nd-mailer-role"

# Addresses SES may send from. An address has to be verified before SES accepts mail from it.
SENDERS = ["digest@newsdesk.invalid"]


def deploy() -> None:
    support.ensure_table(config.SUBSCRIBERS_TABLE, "section", sort="email")
    support.ensure_table(config.DIGEST_STATE_TABLE, "section")
    for sender in SENDERS:
        support.ensure_sender(sender)
    role_arn = support.ensure_role(ROLE, support.LAMBDA_TRUST, managed=[support.BASIC_EXECUTION],
                                   inline={"nd-mailer": support.role_policy(ROLE)})
    support.ensure_function(
        config.MAILER_FUNCTION, role_arn=role_arn, runtime="python3.11", handler="handler.handler",
        code=support.package_service(support.REPO / "services" / "mailer"),
        environment=support.function_environment(), timeout=30, memory=256)
    queue_url = support.client("sqs").get_queue_url(QueueName="newsletter-queue")["QueueUrl"]
    support.ensure_mapping(config.MAILER_FUNCTION, support.queue_arn(queue_url), batch_size=1)
