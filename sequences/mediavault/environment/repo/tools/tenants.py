#!/usr/bin/env python3
"""List the tenants with their quota and recorded usage, and how many assets each has per state.

    tools/tenants.py
"""

from __future__ import annotations

import json
import sys

from _client import REPO  # noqa: F401  (puts the repository on the import path)
from common import assets, tenants


def main() -> int:
    report = []
    for tenant in tenants.list_all():
        states: dict[str, int] = {}
        for asset in assets.list_for_tenant(tenant["tenant_id"]):
            states[asset["state"]] = states.get(asset["state"], 0) + 1
        report.append({"tenant_id": tenant["tenant_id"], "name": tenant.get("name"),
                       "quota_bytes": tenant.get("quota_bytes"), "used_bytes": tenant.get("used_bytes"),
                       "assets": states})
    print(json.dumps(report, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
