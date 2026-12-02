"""The tenant registry (table `tenants`) and the tenants' data (table `tenant_data`)."""

import support

ORDER = 10


def deploy():
    support.ensure_table("tenants", "tenant_id")
    support.ensure_table("tenant_data", "pk", sort="sk")
