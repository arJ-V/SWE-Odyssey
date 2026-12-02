"""Starting and inspecting executions of the rendition machine."""

from __future__ import annotations

import json

from common import aws, config


class InputTooLarge(Exception):
    """The execution input is over the service limit (config.MAX_EXECUTION_INPUT_BYTES)."""


def execution_name(asset: dict) -> str:
    return f"render-{asset['asset_id']}"


def render_input(asset: dict, profiles: list[dict]) -> dict:
    """What one execution needs to render `profiles` for `asset`."""
    metadata = asset.get("metadata") or {}
    return {
        "tenant_id": asset["tenant_id"],
        "asset_id": asset["asset_id"],
        "original_key": asset["original_key"],
        "media_type": asset.get("media_type"),
        "asset": asset,
        "profiles": [dict(profile, metadata=metadata) for profile in profiles],
    }


def start_render(asset: dict, profiles: list[dict], name: str | None = None) -> str:
    """Start the rendition machine for `asset`. Returns the execution ARN."""
    text = json.dumps(render_input(asset, profiles), separators=(",", ":"))
    size = len(text.encode())
    if size > config.MAX_EXECUTION_INPUT_BYTES:
        raise InputTooLarge(f"{asset['asset_id']}: execution input is {size} bytes, "
                            f"the limit is {config.MAX_EXECUTION_INPUT_BYTES}")
    response = aws.client("stepfunctions").start_execution(
        stateMachineArn=aws.machine_arn(config.RENDITION_MACHINE),
        name=name or execution_name(asset), input=text)
    return response["executionArn"]


def executions_for(asset_id: str, status: str | None = None) -> list[dict]:
    """Executions of the rendition machine whose name belongs to this asset, newest first."""
    client = aws.client("stepfunctions")
    args = {"stateMachineArn": aws.machine_arn(config.RENDITION_MACHINE)}
    if status:
        args["statusFilter"] = status
    found = []
    for page in client.get_paginator("list_executions").paginate(**args):
        found += [e for e in page["executions"] if e["name"].startswith(f"render-{asset_id}")]
    return sorted(found, key=lambda e: e["startDate"], reverse=True)
