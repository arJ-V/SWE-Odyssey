"""The catalog: DynamoDB tables `assets` and `tenants`."""

import support

ORDER = 20


def deploy():
    support.ensure_table("assets", "tenant_id", sort="asset_id",
                         indexes=[{"name": "by-asset", "key": "asset_id"}])
    support.ensure_table("tenants", "tenant_id")
