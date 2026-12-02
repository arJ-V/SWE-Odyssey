"""What the worker may do for a tenant: decided by the tenant's own role policy.

The worker function processes every tenant's jobs, so its own role cannot tell tenants apart. For
each job it therefore loads the policy attached to the tenant's role and asks the bundled simulator
whether that policy allows each call it is about to make for the tenant. A call the tenant's policy
does not allow is not made. See docs/adr/0004-tenant-role-policies.md.
"""

from __future__ import annotations

from common import aws, config
from tenancy import policy_sim


class TenantAccessDenied(Exception):
    pass


def tenant_policy(tenant: dict) -> dict:
    role = tenant["resources"]["role"]["name"]
    return aws.client("iam").get_role_policy(RoleName=role, PolicyName=config.TENANT_POLICY_NAME)["PolicyDocument"]


def authorize(policy: dict, action: str, resource: str) -> None:
    decision = policy_sim.evaluate([policy], action, resource)
    if decision != policy_sim.ALLOW:
        raise TenantAccessDenied(f"the tenant's role policy does not allow {action} on {resource} ({decision})")
