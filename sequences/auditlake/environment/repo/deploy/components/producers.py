"""The sample services that emit audit events: Lambdas `svc-accounts`, `svc-billing`, `svc-admin`."""

import support

ORDER = 40
SERVICES = ("svc_accounts", "svc_billing", "svc_admin")


def deploy() -> None:
    for directory in SERVICES:
        support.deploy_service(directory)
