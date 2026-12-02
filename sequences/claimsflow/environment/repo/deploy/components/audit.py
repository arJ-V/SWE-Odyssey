"""Audit trail: event bus cf-bus -> queue cf-audit -> cf-audit-store -> table claim_audit."""

import support

ORDER = 20


def deploy() -> None:
    bus_arn = support.ensure_bus("cf-bus")
    url, arn, _ = support.ensure_queue("cf-audit", {"VisibilityTimeout": "60"})
    rule_arn = support.ensure_rule("cf-audit-all", bus="cf-bus", pattern={"source": ["claimsflow"]},
                                   targets=[{"Id": "audit-queue", "Arn": arn}])
    support.allow_queue_sender(url, arn, "events.amazonaws.com", rule_arn)
    support.service_function("cf-audit-store", "audit", timeout=20)
    support.ensure_mapping("cf-audit-store", arn, batch_size=10)
    support.log(f"audit trail ready on {bus_arn.rsplit('/', 1)[-1]}")
