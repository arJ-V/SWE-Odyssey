"""Loads a function's Lambda layers at cold start.

The account's Lambda service stores layer versions and records which versions a function is
configured with, but it does not unpack them under /opt (docs/adr/0002-shared-layer.md). Every
handler therefore starts with

    from runtime import layers
    layers.load()

which reads the function's own configuration, fetches the content of each layer version it lists
and puts the layer's python/ directory on sys.path. A function keeps running the versions it was
configured with until its configuration changes, exactly as with mounted layers.
"""

from __future__ import annotations

import io
import os
import sys
import urllib.request
import zipfile

import boto3

ROOT = "/tmp/layers"
_loaded: dict[str, str] = {}


def _retry_guard_refusal(response=None, attempts=0, **_):
    # The account's credential guard refuses a session it could not check in time with a 403 that
    # the SDK does not retry (see common/clients.py); a cold start must not die of that.
    if response is None or attempts >= 8:
        return None
    http = response[0]
    refused = getattr(http, "status_code", None) == 403 and b"Credential blocked" in (getattr(http, "content", b"") or b"")
    return 0.5 * attempts if refused else None


def _client():
    client = boto3.client("lambda", endpoint_url=os.environ.get("AWS_ENDPOINT_URL"))
    client.meta.events.register("needs-retry", _retry_guard_refusal, unique_id="mf-guard-refusal")
    return client


def load() -> dict[str, str]:
    """Make the configured layer versions importable. Returns {layer version ARN: directory}."""
    if _loaded:
        return _loaded
    function = os.environ.get("AWS_LAMBDA_FUNCTION_NAME")
    if not function:          # not running in Lambda (tools and tests import common/ from the repository)
        return _loaded
    lam = _client()
    layers = lam.get_function_configuration(FunctionName=function).get("Layers") or []
    for layer in layers:
        arn = layer["Arn"]
        target = os.path.join(ROOT, arn.split(":layer:", 1)[1].replace(":", "-"))
        if not os.path.isdir(target):
            location = lam.get_layer_version_by_arn(Arn=arn)["Content"]["Location"]
            with urllib.request.urlopen(location, timeout=20) as response:
                archive = zipfile.ZipFile(io.BytesIO(response.read()))
            staging = target + ".part"
            archive.extractall(staging)
            os.replace(staging, target)
        path = os.path.join(target, "python")
        if path not in sys.path:
            sys.path.insert(0, path)
        _loaded[arn] = target
    return _loaded


def versions() -> list[str]:
    """The layer version ARNs this container runs with (for logs and health answers)."""
    return sorted(load())
