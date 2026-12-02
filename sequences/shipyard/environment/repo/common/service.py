"""The entry point every service uses: health checks, the diagnostic view and the HTTP envelope.

    from common import service
    handler = service.entrypoint(work, secrets=("payment-token",))

`work(params, cfg)` gets the request's query parameters and the service's configuration and
returns the JSON-able answer. The same handler answers the pipeline's health check (a direct
invocation with the payload the manifest declares) and `?info=1`, which shows what the running
version was released with.
"""

from __future__ import annotations

import json
import os

from common import config


def _info(context, secrets: tuple[str, ...]) -> dict:
    return {
        "service": os.environ.get("SY_SERVICE"),
        "environment": os.environ.get("SY_ENV"),
        "version": context.function_version,
        "config_hash": os.environ.get("SY_CONFIG_HASH"),
        "config": config.load(),
        "secrets": {name: config.fingerprint(config.secret(name)) for name in secrets},
    }


def _health(context, secrets: tuple[str, ...], probe) -> dict:
    problems = []
    try:
        config.load()
        for name in secrets:
            config.secret(name)
        if probe is not None:
            problems += list(probe(config.load()) or [])
    except Exception as exc:  # noqa: BLE001 - a health check reports, it does not raise
        problems.append(f"{type(exc).__name__}: {exc}")
    return {"ok": not problems, "service": os.environ.get("SY_SERVICE"),
            "config_hash": os.environ.get("SY_CONFIG_HASH"), "problems": problems}


def _reply(status: int, body: dict) -> dict:
    return {"statusCode": status, "headers": {"Content-Type": "application/json"}, "body": json.dumps(body)}


def entrypoint(work, *, secrets: tuple[str, ...] = (), probe=None):
    """Build the Lambda handler of a service. `probe(cfg)` may return a list of health problems."""

    def handler(event, context):
        event = event or {}
        if event.get("action") == "health":
            return _health(context, secrets, probe)
        params = event.get("queryStringParameters") or {}
        if params.get("info"):
            return _reply(200, _info(context, secrets))
        try:
            return _reply(200, work(params, config.load()))
        except (KeyError, ValueError) as exc:
            return _reply(400, {"error": f"{type(exc).__name__}: {exc}"})

    return handler
