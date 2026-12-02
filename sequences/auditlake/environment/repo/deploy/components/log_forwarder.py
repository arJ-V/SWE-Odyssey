"""The log forwarder: Lambda `al-forwarder`, the services' audit log groups and their subscription filters.

Each service writes its audit lines to `/auditlake/<service>`, stream `audit`. The stream is
created here, before the filter is attached, so a service's first line is already delivered.
"""

import support

ORDER = 45
SERVICES = ("svc-accounts", "svc-billing", "svc-admin")
LOG_STREAM = "audit"


def deploy() -> None:
    support.deploy_service("forwarder")
    for service in SERVICES:
        group = f"/auditlake/{service}"
        support.ensure_log_stream(group, LOG_STREAM)
        support.ensure_subscription_filter(group, "to-audit-stream", "al-forwarder")
