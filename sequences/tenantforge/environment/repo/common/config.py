"""Names of the platform's own resources (the ones every tenant shares).

Per-tenant names are not here: they are built by tenancy/names.py.
"""

TENANTS_TABLE = "tenants"
DATA_TABLE = "tenant_data"

BUS = "tf-bus"
AUDIT_QUEUE = "tf-audit"
EVENT_SOURCE = "tenantforge.control"

SHARED_QUEUE = "tf-shared-jobs"

CONTROL_FUNCTION = "tf-control"
PROVISIONER_FUNCTION = "tf-provisioner"
WORKER_FUNCTION = "tf-worker"

API_NAME = "ControlAPI"
API_STAGE = "prod"

PROVISION_MACHINE = "ProvisionTenant"

TIERS = ("basic", "pro")
CELLS = ("a", "b")
DEFAULT_CELL_PARAMETER = "/tf/placement/default-cell"

TENANT_POLICY_NAME = "tenant-access"
