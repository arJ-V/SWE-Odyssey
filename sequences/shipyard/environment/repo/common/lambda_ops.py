"""The Lambda calls the release tooling makes, in one place.

A function is released as a numbered version; the `live` alias names the version that takes
traffic. Callers pass plain function names; qualifiers are a version number or an alias name.
"""

from __future__ import annotations

import json
import time

from botocore.exceptions import ClientError

from common import aws

LIVE = "live"


class OpsError(Exception):
    """A Lambda control-plane call failed in a way the caller should report."""


def _lam():
    return aws.client("lambda")


def exists(function: str) -> bool:
    try:
        _lam().get_function_configuration(FunctionName=function)
        return True
    except ClientError as exc:
        if aws.error_code(exc) == "ResourceNotFoundException":
            return False
        raise


def configuration(function: str, qualifier: str | None = None) -> dict:
    args = {"Qualifier": qualifier} if qualifier else {}
    return _lam().get_function_configuration(FunctionName=function, **args)


def wait_ready(function: str, timeout: float = 120) -> dict:
    """Block until the function's last create or update has finished; return its configuration."""
    deadline = time.monotonic() + timeout
    while True:
        current = configuration(function)
        if current.get("State") == "Failed" or current.get("LastUpdateStatus") == "Failed":
            raise OpsError(f"{function}: {current.get('StateReason') or current.get('LastUpdateStatusReason')}")
        if current.get("State") == "Active" and current.get("LastUpdateStatus") in (None, "Successful"):
            return current
        if time.monotonic() > deadline:
            raise OpsError(f"{function} not ready after {timeout:.0f}s "
                           f"({current.get('State')}/{current.get('LastUpdateStatus')})")
        time.sleep(0.05)


def create(function: str, *, role_arn: str, runtime: str, handler: str, timeout: int, memory: int,
           bucket: str, key: str, environment: dict[str, str]) -> dict:
    for attempt in range(10):
        try:
            _lam().create_function(
                FunctionName=function, Role=role_arn, Runtime=runtime, Handler=handler, Timeout=timeout,
                MemorySize=memory, Code={"S3Bucket": bucket, "S3Key": key}, Environment={"Variables": environment})
            break
        except ClientError as exc:
            # a role created a moment ago may not be assumable yet
            if aws.error_code(exc) != "InvalidParameterValueException" or attempt == 9:
                raise
            time.sleep(2)
    return wait_ready(function)


def update_code(function: str, bucket: str, key: str, *, publish: bool = False) -> dict:
    """Point $LATEST at the artifact. With publish, also cut a version from the result."""
    return _lam().update_function_code(FunctionName=function, S3Bucket=bucket, S3Key=key, Publish=publish)


def update_configuration(function: str, *, environment: dict[str, str], runtime: str, handler: str,
                         timeout: int, memory: int) -> dict:
    return _lam().update_function_configuration(
        FunctionName=function, Runtime=runtime, Handler=handler, Timeout=timeout, MemorySize=memory,
        Environment={"Variables": environment})


def publish_version(function: str, description: str = "") -> dict:
    return _lam().publish_version(FunctionName=function, Description=description)


def delete_version(function: str, version: str) -> None:
    try:
        _lam().delete_function(FunctionName=function, Qualifier=version)
    except ClientError as exc:
        if aws.error_code(exc) != "ResourceNotFoundException":
            raise


def version_exists(function: str, version: str) -> bool:
    try:
        configuration(function, version)
        return True
    except ClientError as exc:
        if aws.error_code(exc) == "ResourceNotFoundException":
            return False
        raise


def alias(function: str, name: str = LIVE) -> dict | None:
    """{"version": "7", "weights": {"8": 0.1}} for the alias, or None when it does not exist."""
    try:
        found = _lam().get_alias(FunctionName=function, Name=name)
    except ClientError as exc:
        if aws.error_code(exc) == "ResourceNotFoundException":
            return None
        raise
    weights = (found.get("RoutingConfig") or {}).get("AdditionalVersionWeights") or {}
    return {"version": found["FunctionVersion"], "weights": dict(weights)}


def set_alias(function: str, version: str, name: str = LIVE) -> None:
    """Send all of the alias's traffic to `version` (the alias is created if missing)."""
    if alias(function, name) is None:
        _lam().create_alias(FunctionName=function, Name=name, FunctionVersion=version)
    else:
        _lam().update_alias(FunctionName=function, Name=name, FunctionVersion=version,
                            RoutingConfig={"AdditionalVersionWeights": {}})


def set_alias_weights(function: str, version: str, weights: dict[str, float], name: str = LIVE) -> None:
    """Keep the alias on `version` and send the given share of traffic to other versions.

    The control plane here refuses to add weights to an alias in place, so the alias is replaced:
    for a few milliseconds `<function>:<name>` does not resolve (docs/adr/0006-alias-is-the-release.md).
    """
    if not weights:
        return set_alias(function, version, name)
    try:
        _lam().delete_alias(FunctionName=function, Name=name)
    except ClientError as exc:
        if aws.error_code(exc) != "ResourceNotFoundException":
            raise
    _lam().create_alias(FunctionName=function, Name=name, FunctionVersion=version,
                        RoutingConfig={"AdditionalVersionWeights": weights})


def invoke(function: str, payload: dict, qualifier: str | None = None) -> dict:
    """Invoke synchronously and return the decoded result; OpsError when the function raised."""
    args = {"Qualifier": qualifier} if qualifier else {}
    response = _lam().invoke(FunctionName=function, Payload=json.dumps(payload).encode(), **args)
    body = response["Payload"].read().decode() or "null"
    if response.get("FunctionError"):
        raise OpsError(f"{function}{':' + qualifier if qualifier else ''} raised: {body[:500]}")
    return json.loads(body)
