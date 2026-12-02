"""Tenant role policies: rendered from iam/templates/<name>.json.j2.

Templates are JSON with `{{ variable }}` placeholders and nothing else (no loops, no conditionals),
so a rendered policy can be read straight off its template. The variables come from the tenant's
recorded resources (context()).
"""

from __future__ import annotations

import json
import re
import uuid
from pathlib import Path

from tenancy import names

TEMPLATES = Path(__file__).resolve().parents[1] / "iam" / "templates"
_PLACEHOLDER = re.compile(r"\{\{\s*([a-z_]+)\s*\}\}")
FIXTURE_REGION, FIXTURE_ACCOUNT = "us-east-1", "000000000000"


class TemplateError(ValueError):
    pass


def render(template: str, context: dict[str, str]) -> dict:
    path = TEMPLATES / f"{template}.json.j2"
    if not path.is_file():
        raise TemplateError(f"no template iam/templates/{template}.json.j2")

    def substitute(match: re.Match) -> str:
        if match.group(1) not in context:
            raise TemplateError(f"iam/templates/{template}.json.j2 uses {match.group(1)!r}, "
                                f"which the tenant's record does not provide")
        return str(context[match.group(1)])

    try:
        return json.loads(_PLACEHOLDER.sub(substitute, path.read_text()))
    except ValueError as exc:
        raise TemplateError(f"iam/templates/{template}.json.j2 does not render to JSON: {exc}") from None


def context(tenant: dict) -> dict[str, str]:
    """Template variables for a tenant, taken from what its handlers recorded."""
    resources = tenant["resources"]
    queue = resources["queue"]
    region, account = queue["arn"].split(":")[3:5]
    return {
        "tenant_id": tenant["tenant_id"],
        "cell": tenant["cell"],
        "region": region,
        "account_id": account,
        "queue_arn": queue["arn"],
        "dlq_arn": queue["dlq_arn"],
        "parameter_arn": names.parameter_arn(region, account, resources["parameters"]["path"]),
        "secret_arn": resources["secret"]["arn"],
    }


def kind_arns(kind: str, tenant: dict) -> list[str]:
    """The ARNs a tenant owns for one manifest kind (what a policy test case with `kind:` means)."""
    entry = tenant["resources"][kind]
    region, account = tenant["resources"]["queue"]["arn"].split(":")[3:5]
    if kind == "queue":
        return [entry["arn"], entry["dlq_arn"]]
    if kind == "mapping":
        return [names.mapping_arn(region, account, entry["uuid"])]
    if kind == "parameters":
        base = names.parameter_arn(region, account, entry["path"])
        return [base, f"{base}/limits/max_payload_bytes"]
    if kind == "secret":
        return [entry["arn"]]
    if kind == "role":
        return [entry["arn"]]
    if kind == "api_key":
        return [names.api_key_arn(region, entry["id"])]
    raise TemplateError(f"no ARNs are defined for kind {kind!r}")


def fixture(tenant_id: str, cell: str = "a") -> dict:
    """A tenant as provisioning would record it, with made-up ids: for policy tests, offline."""
    region, account = FIXTURE_REGION, FIXTURE_ACCOUNT
    fake = uuid.uuid5(uuid.NAMESPACE_DNS, tenant_id)
    return {"tenant_id": tenant_id, "cell": cell, "tier": "basic", "state": "active", "queue_mode": "dedicated",
            "resources": {
                "queue": {"url": f"http://sqs.invalid/{account}/{names.queue(tenant_id)}",
                          "arn": names.sqs_arn(region, account, names.queue(tenant_id)),
                          "dlq_url": f"http://sqs.invalid/{account}/{names.dlq(tenant_id)}",
                          "dlq_arn": names.sqs_arn(region, account, names.dlq(tenant_id))},
                "mapping": {"uuid": str(fake)},
                "parameters": {"path": names.parameter_path(tenant_id), "count": 14},
                "secret": {"name": names.secret(tenant_id),
                           "arn": f"arn:aws:secretsmanager:{region}:{account}:secret:{names.secret(tenant_id)}-{fake.hex[:6]}"},
                "role": {"name": names.role(tenant_id), "arn": names.role_arn(account, names.role(tenant_id))},
                "api_key": {"id": fake.hex[:10], "usage_plan_id": "plan000001"},
            }}
