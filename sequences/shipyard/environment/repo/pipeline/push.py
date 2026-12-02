"""The legacy release path: `shipctl push --force <service>`.

It predates the pipeline: it builds the service and overwrites the function in place ($LATEST).
There is no health check, no lock and no release record. Only services whose manifest says
`release: legacy-push` may still use it.
"""

from __future__ import annotations

import support
from common import config, lambda_ops as ops
from pipeline import manifest as manifests, settings


def push(service: str, role_arn: str | None = None) -> dict:
    conf = settings.load()
    manifest = manifests.load(service)
    if not manifest.legacy:
        raise manifests.ManifestError(f"{service} is released by the pipeline; use `shipctl deploy {service}`")
    resolved = config.resolve(service, conf.environment, list(manifest.config))
    environment = config.environment_for(service, conf.environment, resolved)
    code = support.package_service(manifest.directory)
    settings_ = dict(runtime=manifest.runtime, handler=manifest.handler, timeout=manifest.timeout, memory=manifest.memory)
    if not ops.exists(service):
        if role_arn is None:
            raise ops.OpsError(f"{service} does not exist yet; create it with deploy/deploy.py --component services")
        support.ensure_function(service, role_arn=role_arn, code=code, environment=environment, **settings_)
    else:
        lam = support.client("lambda")
        ops.wait_ready(service)
        lam.update_function_code(FunctionName=service, ZipFile=code)
        ops.wait_ready(service)
        ops.update_configuration(service, environment=environment, **settings_)
        ops.wait_ready(service)
    current = ops.configuration(service)
    return {"service": service, "code_sha256": current["CodeSha256"], "config_hash": environment["SY_CONFIG_HASH"]}
