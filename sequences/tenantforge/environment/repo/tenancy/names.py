"""Every per-tenant name in the account is built here, and nowhere else.

A tenant id is 12 lowercase base32 characters. Names are `t-<id>-<purpose>` or a path that contains
the id, so an operator can tell from any resource which tenant owns it, and an IAM pattern can be
written per tenant.
"""

from __future__ import annotations

import re

TENANT_ID = re.compile(r"^[a-z2-7]{12}$")


def check(tenant_id: str) -> str:
    if not isinstance(tenant_id, str) or not TENANT_ID.match(tenant_id):
        raise ValueError(f"not a tenant id: {tenant_id!r}")
    return tenant_id


def queue(tenant_id: str) -> str:
    return f"t-{check(tenant_id)}-jobs"


def dlq(tenant_id: str) -> str:
    return f"t-{check(tenant_id)}-jobs-dlq"


def parameter_path(tenant_id: str) -> str:
    return f"/tf/tenants/{check(tenant_id)}/"


def secret(tenant_id: str) -> str:
    return f"tf/{check(tenant_id)}/webhook-signing"


def role(tenant_id: str) -> str:
    return f"tf-{check(tenant_id)}-worker"


def api_key(tenant_id: str) -> str:
    return f"t-{check(tenant_id)}-key"


def data_key(tenant_id: str) -> str:
    """Partition key of the tenant's items in tenant_data."""
    return f"TENANT#{check(tenant_id)}"


def fault_parameter(tenant_id: str) -> str:
    """Where a fault drill for this tenant is configured (docs/runbooks/fault-drills.md)."""
    return f"/tf/faults/{check(tenant_id)}"


def queue_tombstone(queue_name: str) -> str:
    """Where the deletion time of a queue name is kept (docs/adr/0006-queue-name-cooldown.md)."""
    return f"/tf/tombstones/queues/{queue_name}"


def cell_path(cell: str) -> str:
    return f"/tf/cells/{cell}/"


# --- ARNs derived from names ------------------------------------------------------------------

def sqs_arn(region: str, account: str, name: str) -> str:
    return f"arn:aws:sqs:{region}:{account}:{name}"


def parameter_arn(region: str, account: str, path: str) -> str:
    """The ARN of a parameter path, without a trailing slash."""
    return f"arn:aws:ssm:{region}:{account}:parameter{path.rstrip('/')}"


def role_arn(account: str, name: str) -> str:
    return f"arn:aws:iam::{account}:role/{name}"


def mapping_arn(region: str, account: str, uuid: str) -> str:
    return f"arn:aws:lambda:{region}:{account}:event-source-mapping:{uuid}"


def api_key_arn(region: str, key_id: str) -> str:
    return f"arn:aws:apigateway:{region}::/apikeys/{key_id}"
