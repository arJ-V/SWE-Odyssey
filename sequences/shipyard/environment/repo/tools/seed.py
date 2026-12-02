#!/usr/bin/env python3
"""Give a service its release history in a new environment.

    python3 tools/seed.py <service> --role-arn ARN     (deploy/components/services.py calls import_history)

A new environment has no versions and no release records, so nothing could be compared with or
gone back to. This imports the releases listed in tools/seed_history.yaml: for each one it
publishes a version with that release's configuration and writes its release record (kind
`import`), then points the `live` alias at the last. Imported versions are not invoked.
It only ever runs for a function that does not exist yet.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
for entry in (REPO / "deploy", REPO):
    if str(entry) not in sys.path:
        sys.path.insert(0, str(entry))

import yaml  # noqa: E402

import support  # noqa: E402
from common import aws, config, lambda_ops as ops  # noqa: E402
from pipeline import manifest as manifests, records, settings  # noqa: E402

HISTORY = Path(__file__).resolve().with_name("seed_history.yaml")


def import_history(service: str, role_arn: str) -> list[str]:
    """Create the function with its past releases; returns the versions published."""
    if ops.exists(service):
        raise SystemExit(f"{service} already exists; its history is not imported twice")
    conf, manifest = settings.load(), manifests.load(service)
    history = (yaml.safe_load(HISTORY.read_text()) or {}).get(service) or []
    if not history:
        raise SystemExit(f"tools/seed_history.yaml has no releases for {service}")
    data = support.package_service(manifest.directory)
    digest = hashlib.sha256(data).digest()
    key = f"builds/{service}/{digest.hex()}.zip"
    aws.client("s3").put_object(Bucket=conf.artifact_bucket, Key=key, Body=data,
                                Metadata={"sha256": digest.hex(), "service": service})
    current = config.resolve(service, conf.environment, list(manifest.config))
    shape = dict(runtime=manifest.runtime, handler=manifest.handler, timeout=manifest.timeout, memory=manifest.memory)
    versions: list[str] = []
    for entry in history:
        resolved = {name: str(entry.get("config", {}).get(name, value)) for name, value in current.items()}
        environment = config.environment_for(service, conf.environment, resolved)
        if not versions:
            ops.create(service, role_arn=role_arn, bucket=conf.artifact_bucket, key=key, environment=environment, **shape)
        else:
            ops.update_configuration(service, environment=environment, **shape)
            ops.wait_ready(service)
        published = ops.publish_version(service, description=f"release {entry['release_number']} (imported)")
        records.put({
            "service": service, "release_id": records.new_release_id(entry["at"]), "kind": "import",
            "status": "succeeded", "release_number": int(entry["release_number"]), "environment": conf.environment,
            "started_at": entry["at"], "finished_at": entry["at"], "deployed_by": entry["by"],
            "version": published["Version"], "previous_version": versions[-1] if versions else None,
            "code_sha256": base64.b64encode(digest).decode(), "config_hash": environment["SY_CONFIG_HASH"],
            "artifact": key, "stages": []}, new=True)
        versions.append(published["Version"])
    ops.set_alias(service, versions[-1])
    return versions


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("service")
    parser.add_argument("--role-arn", required=True)
    args = parser.parse_args()
    print(f"{args.service}: imported versions {', '.join(import_history(args.service, args.role_arn))}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
