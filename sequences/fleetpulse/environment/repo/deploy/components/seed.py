"""Fleet administration function fp-seeder, and the seed data (written once per account)."""

import json

import boto3
from botocore.config import Config

import support

ORDER = 80


def _seed() -> dict:
    """Invoke fp-seeder and wait for it. Seeding can take minutes on a busy account, and a retried
    invocation would seed twice, so this call has a long read timeout and no retry."""
    client = boto3.client("lambda", endpoint_url=support.ENDPOINT, config=Config(
        region_name=support.REGION, retries={"max_attempts": 1, "mode": "standard"}, connect_timeout=10, read_timeout=880))
    response = client.invoke(FunctionName="fp-seeder", Payload=b"{}")
    body = response["Payload"].read().decode() or "null"
    if response.get("FunctionError"):
        raise RuntimeError(f"fp-seeder failed: {body[:2000]}")
    return json.loads(body)


def deploy() -> None:
    support.deploy_service("fp-seeder", "seeder", timeout=870, memory=512)
    result = _seed()
    if result.get("skipped"):
        support.log("seed: already present")
    else:
        support.log(f"seed: {result['devices']} devices, {result['readings']} readings, {result['hour_items']} hour items, "
                    f"{result['minute_items']} minute items, {result['archive_objects']} archive objects")
