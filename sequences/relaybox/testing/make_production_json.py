#!/usr/bin/env python3
"""Write testing/production.json, the production facts graders need, from the generator's facts
(environment/platform/production/facts.json): the named endpoints' secrets and a few counts. Run after
environment/platform/production/build.py, then sync_helpers.sh."""
import json
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
PROD = HERE.parent / "environment" / "platform" / "production"
facts = json.loads((PROD / "facts.json").read_text())
named = {e["id"] for e in yaml.safe_load((PROD / "seed-v1" / "03_endpoints.yaml").read_text())["endpoints"]}
keep = ("ember_probe", "tenants_without_quota", "counts", "legacy_messages", "legacy_queued", "legacy_redelivered",
        "expedited", "breaker_override", "console", "quota_weights", "contracted_weights", "breaker_policies",
        "down_endpoints", "contracted_weights_extra", "pinned_singletons", "audit_sinks",
        "legacy_staging", "stuck_in_flight", "paused_kept", "legacy_resent", "hammered_retries",
        "hand_pushed_retries", "replayed_retries")
out = {k: facts[k] for k in keep if k in facts}
out["endpoint_secrets"] = {k: v for k, v in facts["endpoint_secrets"].items() if k in named}
(HERE / "production.json").write_text(json.dumps(out, indent=1, sort_keys=True) + "\n")
print("testing/production.json written")
