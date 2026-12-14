"""State documents for the tools' tests (inventory, costreport, access-review).

The tests never call AWS. A tool reads state through tools/inventory/statefiles.py, either from a
directory laid out by state key (`--state-dir`, which is what these tests use) or from tp-tfstate.
`world()` builds the state of the fixture repository (tests/fixtures/repo) in one environment the way
OpenTofu writes it: besides the attributes the tools keep, others that no report needs (a parameter's
value, a key reuse period, a stream view type). `UNSEEN` lists their values, so a test can assert
that no report ever prints one.

Run from the repository root: `pytest tools` (or `make test`).
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
FIXTURES = Path(__file__).resolve().parent / "fixtures"
ACCOUNT = "000000000000"
for entry in (ROOT, ROOT / "tools" / "inventory"):
    if str(entry) not in sys.path:
        sys.path.insert(0, str(entry))


def borrow_planectl_packages() -> None:
    """planectl's parts need PyYAML (and python-hcl2 for code), installed for the `python3` that runs
    bin/planectl; when pytest runs from another environment, borrow that interpreter's packages."""
    try:
        import hcl2  # noqa: F401
        import yaml  # noqa: F401
        return
    except ImportError:
        pass
    python = shutil.which("python3")
    if not python:
        return
    done = subprocess.run([python, "-c", "import json, sys; print(json.dumps(sys.path))"],
                          capture_output=True, text=True)
    if done.returncode != 0:
        return
    for entry in json.loads(done.stdout or "[]"):
        if entry and entry.endswith("site-packages") and entry not in sys.path:
            sys.path.append(entry)


borrow_planectl_packages()

# Values the provider records that no tool may print (they are dropped when a state is read).
UNSEEN = ("reuse-period-77", "confirm-timeout-77", "stream-view-77", "param-value-77", "role-description-77")


# --- builders ---------------------------------------------------------------------------------------

def resource(rtype: str, name: str, attributes: dict | list, module: str | None = None,
             mode: str = "managed") -> dict:
    """One resource block; a list of attribute dicts makes indexed instances (a dict of them: keyed)."""
    if isinstance(attributes, dict) and attributes.get("__keys__"):
        instances = [{"index_key": k, "attributes": v} for k, v in attributes["__keys__"].items()]
    elif isinstance(attributes, list):
        instances = [{"index_key": i, "attributes": a} for i, a in enumerate(attributes)]
    else:
        instances = [{"attributes": attributes}]
    block = {"mode": mode, "type": rtype, "name": name, "provider": 'provider["registry.opentofu.org/hashicorp/aws"]',
             "instances": instances}
    if module:
        block["module"] = module
    return block


def keyed(**instances) -> dict:
    return {"__keys__": instances}


def state(*resources: dict, serial: int = 4) -> dict:
    return {"version": 4, "terraform_version": "1.8.5", "serial": serial, "lineage": "fixture",
            "outputs": {}, "resources": list(resources)}


def arn(service: str, rest: str, region: str = "us-east-1") -> str:
    return f"arn:aws:{service}:{region}:{ACCOUNT}:{rest}"


def tags(env: str, service: str, owner: str) -> dict:
    return {"env": env, "service": service, "owner": owner}


def policy(*statements: dict) -> str:
    return json.dumps({"Version": "2012-10-17", "Statement": list(statements)})


def allow(actions, resources, sid: str | None = None, **extra) -> dict:
    stmt = {"Effect": "Allow", "Action": actions, "Resource": resources}
    if sid:
        stmt["Sid"] = sid
    stmt.update(extra)
    return stmt


def trust(*services: str) -> str:
    return policy({"Effect": "Allow", "Action": "sts:AssumeRole",
                   "Principal": {"Service": list(services) if len(services) > 1 else services[0]}})


def role(module: str, name: str, policies: dict[str, str], principals=("ecs-tasks.amazonaws.com",)) -> list[dict]:
    """A role/v2.0 role: the role and one aws_iam_role_policy per policy, as OpenTofu records them."""
    role_attrs = {"name": name, "arn": f"arn:aws:iam::{ACCOUNT}:role/{name}", "id": name,
                  "assume_role_policy": trust(*principals), "managed_policy_arns": [],
                  "description": "role-description-77", "max_session_duration": 3600}
    return [resource("aws_iam_role", "this", role_attrs, module),
            resource("aws_iam_role_policy", "this",
                     keyed(**{p: {"name": p, "role": name, "id": f"{name}:{p}", "policy": doc}
                              for p, doc in policies.items()}), module)]


def world(env: str) -> dict[str, dict]:
    """State documents of the fixture repository's stacks in one environment, by state key."""
    o = tags(env, "orders", "team-orders")
    orders_table = arn("dynamodb", f"table/tp-{env}-orders-orders")
    events = arn("sqs", f"tp-{env}-orders-events")
    archive = f"tp-{env}-orders-archive-{ACCOUNT}"
    platform = state(
        resource("aws_sns_topic", "this", {"name": f"tp-{env}-platform-alerts", "arn": arn("sns", f"tp-{env}-platform-alerts"),
                                           "fifo_topic": False, "tags": tags(env, "platform", "team-platform")}, "module.alerts"),
        resource("aws_ssm_parameter", "this", {"name": f"/tp/{env}/platform/release", "arn": arn("ssm", f"parameter/tp/{env}/platform/release"),
                                               "type": "String", "tier": "Standard", "value": "param-value-77"}, "module.release"),
        resource("aws_caller_identity", "current", {"account_id": ACCOUNT}, "module.alerts", mode="data"),
    )
    orders = state(
        resource("aws_sqs_queue", "this", {"name": f"tp-{env}-orders-events", "arn": events, "id": f"https://sqs/{ACCOUNT}/tp-{env}-orders-events",
                                           "fifo_queue": False, "kms_data_key_reuse_period_seconds": "reuse-period-77", "tags": o}, "module.events"),
        resource("aws_sqs_queue", "dlq", {"name": f"tp-{env}-orders-events-dlq", "arn": events + "-dlq", "fifo_queue": False}, "module.events"),
        resource("aws_sns_topic", "this", {"name": f"tp-{env}-orders-placed", "arn": arn("sns", f"tp-{env}-orders-placed")}, "module.placed"),
        resource("aws_sns_topic_subscription", "this", {"arn": arn("sns", f"tp-{env}-orders-placed:5f1c"), "protocol": "sqs",
                                                        "topic_arn": arn("sns", f"tp-{env}-orders-placed"), "endpoint": events,
                                                        "confirmation_timeout_in_minutes": "confirm-timeout-77"}, "module.events"),
        resource("aws_sqs_queue_policy", "this", {"queue_url": f"https://sqs/{ACCOUNT}/tp-{env}-orders-events", "policy": "{}"}, "module.events"),
        resource("aws_dynamodb_table", "this", {"name": f"tp-{env}-orders-orders", "arn": orders_table, "billing_mode": "PAY_PER_REQUEST",
                                                "read_capacity": 0, "write_capacity": 0,
                                                "stream_view_type": "stream-view-77"}, "module.orders"),
        resource("aws_dynamodb_table", "this", {"name": f"tp-{env}-orders-counters", "arn": arn("dynamodb", f"table/tp-{env}-orders-counters"),
                                                "billing_mode": "PROVISIONED", "read_capacity": 10, "write_capacity": 5}, "module.counters"),
        resource("aws_s3_bucket", "this", {"bucket": archive, "arn": f"arn:aws:s3:::{archive}", "id": archive}, "module.archive"),
        resource("aws_s3_bucket_versioning", "this", {"bucket": archive, "id": archive}, "module.archive"),
        resource("aws_kms_key", "this", {"arn": arn("kms", f"key/{env}-key-1"), "key_id": f"{env}-key-1",
                                         "customer_master_key_spec": "SYMMETRIC_DEFAULT"}, "module.key"),
        resource("aws_kms_alias", "this", {"name": f"alias/tp-{env}-orders", "arn": arn("kms", f"alias/tp-{env}-orders")}, "module.key"),
        *role("module.api", f"tp-{env}-orders-api", {
            "main": policy(allow(["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:Query"], orders_table),
                           allow("sqs:SendMessage", events)),
        }),
        *role("module.archiver", f"tp-{env}-orders-archiver", {
            "main": policy(allow(["s3:PutObject"], f"arn:aws:s3:::{archive}/orders/*"),
                           allow(["dynamodb:Query"], orders_table)),
        }, principals=("lambda.amazonaws.com",)),
    )
    shipping = state(
        *role("module.labeler", f"tp-{env}-shipping-labeler", {
            "orders": policy(allow(["dynamodb:GetItem"], orders_table, sid="ReadOrders")),
            "labels": policy(allow(["s3:GetObject", "s3:PutObject", "s3:DeleteObject"], f"arn:aws:s3:::{archive}/labels/*")),
        }),
        resource("aws_cloudwatch_log_group", "this", {"name": f"/aws/lambda/tp-{env}-shipping-labels", "arn": arn("logs", "log-group:x"),
                                                      "retention_in_days": 30}, "module.labels"),
    )
    return {f"{env}/platform/terraform.tfstate": platform, f"{env}/orders/terraform.tfstate": orders,
            f"{env}/shipping/terraform.tfstate": shipping}


def write_states(directory: Path, docs: dict[str, dict]) -> Path:
    for key, doc in docs.items():
        path = directory / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(doc, indent=1))
    return directory


def copy_repo(target: Path) -> Path:
    shutil.copytree(FIXTURES / "repo", target)
    return target
