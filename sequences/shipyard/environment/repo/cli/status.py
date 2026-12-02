"""shipctl status [<service>]: what is live."""

from __future__ import annotations

from cli import emit, fail


def register(sub) -> None:
    p = sub.add_parser("status", help="what is live: alias, version, last release")
    p.add_argument("service", nargs="?")
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=run)


def describe(service: str) -> dict:
    from common import lambda_ops as ops
    from pipeline import lock, manifest as manifests, records

    manifest = manifests.load(service)
    if not ops.exists(service):
        return {"service": service, "deployed": False}
    live = ops.alias(service)
    target = ops.configuration(service, live["version"] if live else None)
    last = records.last_successful(service)
    return {
        "service": service, "deployed": True, "release_path": "legacy-push" if manifest.legacy else "pipeline",
        "alias": live, "version": target["Version"], "code_sha256": target["CodeSha256"],
        "config_hash": target.get("Environment", {}).get("Variables", {}).get("SY_CONFIG_HASH"),
        "last_release": {key: last.get(key) for key in ("release_id", "release_number", "version", "status", "finished_at")}
        if last else None,
        "lock": lock.read(service),
    }


def lines(rows: list[dict]):
    for row in rows:
        if not row["deployed"]:
            yield f"{row['service']:14} not deployed"
            continue
        alias = row["alias"]
        where = (f"live -> {alias['version']}" + (f" weights {alias['weights']}" if alias["weights"] else "")) if alias \
            else "no alias ($LATEST)"
        last = row["last_release"]
        yield (f"{row['service']:14} {where:22} " + (f"release {last['release_id']} (#{last['release_number']})" if last
                                                     else "no release record")
               + (f"  LOCKED by {row['lock']['holder'] or row['lock']['owner']}" if row["lock"] else ""))


def run(args) -> int:
    from pipeline import manifest as manifests

    try:
        names = [args.service] if args.service else manifests.services()
        rows = [describe(name) for name in names]
    except manifests.ManifestError as exc:
        return fail(str(exc))
    emit(rows, args.json, lines)
    return 0
