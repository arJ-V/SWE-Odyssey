"""Limits that production enforces and the emulated account does not.

A request that AWS would refuse must not succeed here and then fail on the day it meets the real
service. The client factory attaches these checks to the clients it builds; each one raises the
error AWS returns, before anything is sent.
"""

from __future__ import annotations

from botocore.exceptions import ClientError

SQS_MAX_DELAY_SECONDS = 900


def _refuse(operation: str, code: str, message: str):
    raise ClientError({"Error": {"Code": code, "Message": message, "Type": "Sender"},
                       "ResponseMetadata": {"HTTPStatusCode": 400}}, operation)


def _check_delay(params, model, **_):
    entries = params.get("Entries") if model.name == "SendMessageBatch" else [params]
    for entry in entries or []:
        delay = entry.get("DelaySeconds")
        if delay is not None and not 0 <= int(delay) <= SQS_MAX_DELAY_SECONDS:
            _refuse(model.name, "InvalidParameterValue",
                    f"Value {delay} for parameter DelaySeconds is invalid. Reason: DelaySeconds must be >= 0 and <= 900.")


def attach(client) -> None:
    """Register the checks on an SQS client."""
    events = client.meta.events
    events.register("provide-client-params.sqs.SendMessage", _check_delay, unique_id="mf-parity-delay")
    events.register("provide-client-params.sqs.SendMessageBatch", _check_delay, unique_id="mf-parity-delay-batch")
