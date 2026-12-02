"""publish: check the configuration contract, then turn the artifact into a new function version."""

from __future__ import annotations

from common import config, lambda_ops as ops


def run(ctx) -> dict:
    manifest = ctx.manifest
    ctx.config = config.resolve(ctx.service, ctx.environment, list(manifest.config))
    ctx.config_hash = config.config_hash(ctx.config)

    published = ops.update_code(ctx.function, ctx.artifact.bucket, ctx.artifact.key, publish=True)
    current = ops.configuration(ctx.function)
    wanted = config.environment_for(ctx.service, ctx.environment, ctx.config)
    if (current.get("Environment", {}).get("Variables") != wanted or current["Handler"] != manifest.handler
            or current["Runtime"] != manifest.runtime or current["Timeout"] != manifest.timeout
            or current["MemorySize"] != manifest.memory):
        ops.update_configuration(ctx.function, environment=wanted, runtime=manifest.runtime,
                                 handler=manifest.handler, timeout=manifest.timeout, memory=manifest.memory)
    ctx.version = published["Version"]
    return {"version": ctx.version, "config_hash": ctx.config_hash}


def rollback(ctx) -> None:
    """Drop the version this deploy cut, unless it is the one taking traffic."""
    live = ops.alias(ctx.function)
    if ctx.version and (live is None or (ctx.version != live["version"] and ctx.version not in live["weights"])):
        ops.delete_version(ctx.function, ctx.version)
