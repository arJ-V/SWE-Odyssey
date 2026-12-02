"""shipctl push --force <service>: the legacy in-place release (pipeline/push.py)."""

from __future__ import annotations

from cli import emit, fail


def register(sub) -> None:
    p = sub.add_parser("push", help="legacy: overwrite a service in place, without the pipeline")
    p.add_argument("service")
    p.add_argument("--force", action="store_true", help="required: acknowledges that nothing is checked or recorded")
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=run)


def run(args) -> int:
    from common.config import ConfigError
    from common.lambda_ops import OpsError
    from pipeline import push
    from pipeline.manifest import ManifestError

    if not args.force:
        return fail("push overwrites the function in place; pass --force to do that", 2)
    try:
        result = push.push(args.service)
    except (ManifestError, ConfigError, OpsError) as exc:
        return fail(str(exc))
    emit(result, args.json, lambda r: [f"{r['service']}: pushed, code {r['code_sha256']}"])
    return 0
