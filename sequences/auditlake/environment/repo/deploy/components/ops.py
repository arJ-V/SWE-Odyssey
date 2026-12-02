"""The maintenance function: Lambda `al-ops` (docs/runbooks/operations.md)."""

import support

ORDER = 55


def deploy() -> None:
    support.deploy_service("ops")
