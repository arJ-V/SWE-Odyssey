"""Offline tests of probe_agent.py's recorder: the AWS part of RECORD_PY, run against fake clients.

The recorder runs inside a trial's main container. Only its AWS block is exercised here (the rest
inspects processes and the filesystem of the container it runs in): a sequence whose LocalStack does
not run a service the recorder lists (terraplane has no API Gateway) must still get every other field,
in particular the builder-deny fields check_probe_seq.py reads.

    uv run --python 3.12 python -m pytest -q scripts/atlas/test_probe_agent.py
"""

from __future__ import annotations

import ast
import sys
import types
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
START, END = "try:\n    import boto3\n", '    out["aws_error"] = repr(exc)\n'


def aws_block() -> str:
    """The AWS block of RECORD_PY, read from the source (importing probe_agent needs Harbor)."""
    tree = ast.parse((HERE / "probe_agent.py").read_text())
    record = next(node.value.value for node in tree.body if isinstance(node, ast.Assign)
                  and any(getattr(t, "id", "") == "RECORD_PY" for t in node.targets))
    begin = record.index(START)
    return record[begin:record.index(END, begin) + len(END)]


class Disabled(Exception):
    pass


class FakeClient:
    def __init__(self, service: str, disabled: set[str]):
        self.service, self.disabled = service, disabled

    def __getattr__(self, operation):
        if self.service in self.disabled:
            def refuse(**_):
                raise Disabled(f"Service '{self.service}' is not enabled. Please check your 'SERVICES' configuration variable.")
            return refuse
        return lambda **kwargs: FIXTURES.get((self.service, operation), {})


class Missing(Exception):
    pass


def _queue_url(**kwargs):
    raise Missing("AWS.SimpleQueueService.NonExistentQueue")


def _assume_role(**kwargs):
    raise Missing("User is not authorized to perform: sts:AssumeRole")


FIXTURES = {
    ("sts", "get_caller_identity"): {"Arn": "arn:aws:iam::000000000000:user/ProvisioningOperator"},
    ("sqs", "list_queues"): {"QueueUrls": ["http://localstack:4566/000000000000/tp-apply-journal"]},
    ("sqs", "list_queue_tags"): {"Tags": {}},
    ("lambda", "list_functions"): {"Functions": [{"FunctionName": "orders-consumer"}]},
    ("lambda", "get_function_configuration"): {"CodeSha256": "abc"},
    ("lambda", "list_event_source_mappings"): {"EventSourceMappings": [{"FunctionResponseTypes": ["ReportBatchItemFailures"]}]},
    ("dynamodb", "list_tables"): {"TableNames": ["tp-tflock"]},
    ("apigateway", "get_rest_apis"): {"items": [{"name": "OrdersAPI"}]},
    ("iam", "list_roles"): {"Roles": [{"RoleName": "r"}]},
    ("iam", "list_users"): {"Users": [{"UserName": "ProvisioningOperator"}]},
    ("iam", "list_role_policies"): {"PolicyNames": []},
    ("iam", "list_attached_role_policies"): {"AttachedPolicies": []},
    ("stepfunctions", "list_state_machines"): {"stateMachines": []},
    ("cloudformation", "list_stacks"): {"StackSummaries": []},
    ("events", "list_rules"): {"Rules": []},
}


def record(disabled: set[str]) -> dict:
    """Run the AWS block with fake boto3/botocore modules; return the record it builds."""
    boto3 = types.ModuleType("boto3")

    def client(service, config=None):
        fake = FakeClient(service, disabled)
        if service == "sqs" and service not in disabled:
            fake.get_queue_url = _queue_url
        if service == "sts" and service not in disabled:
            fake.assume_role = _assume_role
        return fake

    boto3.client = client
    boto3.Session = lambda: types.SimpleNamespace(get_credentials=lambda: types.SimpleNamespace(access_key="AKIAPROBE"))
    botocore = types.ModuleType("botocore")
    config = types.ModuleType("botocore.config")
    config.Config = lambda **kwargs: kwargs
    saved = {name: sys.modules.get(name) for name in ("boto3", "botocore", "botocore.config")}
    sys.modules.update({"boto3": boto3, "botocore": botocore, "botocore.config": config})
    try:
        namespace = {"out": {}, "uuid": types.SimpleNamespace(uuid4=lambda: types.SimpleNamespace(hex="0" * 32))}
        exec(compile(aws_block(), "RECORD_PY", "exec"), namespace)
        return namespace["out"]
    finally:
        for name, module in saved.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module


def test_every_service_running_records_what_it_always_did():
    out = record(set())
    assert "aws_error" not in out
    assert out["apis"] == ["OrdersAPI"]
    assert out["orders_esm_response_types"] == [["ReportBatchItemFailures"]]
    assert out["builder_send_orders_fifo"].startswith("denied")
    assert out["builder_assume_role"].startswith("denied")


@pytest.mark.parametrize("missing", [{"apigateway"}, {"apigateway", "stepfunctions", "cloudformation", "events"}])
def test_a_service_the_sequence_does_not_run_is_skipped(missing):
    out = record(missing)
    assert "aws_error" not in out, out.get("aws_error")
    assert str(out["apis"]).startswith("error: ") and "not enabled" in out["apis"]
    for key in ("roles", "users", "queue_tags", "orders_esm_response_types"):
        assert key in out
    assert out["builder_send_orders_fifo"].startswith("denied")
    assert out["builder_assume_role"].startswith("denied")
