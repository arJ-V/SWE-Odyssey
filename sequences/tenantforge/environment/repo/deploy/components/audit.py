"""Lifecycle events: the tf-bus event bus and the tf-audit queue that keeps everything published on it."""

import support

ORDER = 15


def deploy():
    support.ensure_bus("tf-bus")
    url, arn, _ = support.ensure_queue("tf-audit", {"MessageRetentionPeriod": "1209600"})
    rule = support.ensure_rule("tf-audit-all", bus="tf-bus", pattern={"source": [{"prefix": "tenantforge."}]},
                               targets=[{"Id": "audit-queue", "Arn": arn}])
    support.allow_queue_sender(url, arn, "events.amazonaws.com", rule)
