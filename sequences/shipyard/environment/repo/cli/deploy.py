"""shipctl deploy <service>: release a service through the pipeline."""

from __future__ import annotations

from cli import emit, fail


def register(sub) -> None:
    p = sub.add_parser("deploy", help="release a service through the pipeline")
    p.add_argument("service")
    p.add_argument("--json", action="store_true", help="print the final release record as JSON")
    p.set_defaults(run=run)


def summary(record: dict):
    yield (f"{record['service']} {record['release_id']}: {record['status']}"
           + (f" at {record['failed_stage']} ({record.get('error')})" if record.get("failed_stage") else "")
           + (f", version {record['version']}" if record.get("version") else ""))


def run(args) -> int:
    from common.config import ConfigError
    from pipeline import runner
    from pipeline.lock import LockHeld
    from pipeline.manifest import ManifestError

    try:
        record = runner.deploy(args.service)
    except runner.DeployFailed as exc:
        emit(exc.record, args.json, summary)
        return 1
    except (LockHeld, ManifestError, ConfigError) as exc:
        return fail(str(exc))
    emit(record, args.json, summary)
    return 0
