"""The services: roles, functions and their release (first release of a new environment included)."""

import json
import sys

import support

if str(support.REPO) not in sys.path:
    sys.path.insert(0, str(support.REPO))

from common import lambda_ops as ops  # noqa: E402
from pipeline import manifest as manifests, push, runner  # noqa: E402
from tools import seed  # noqa: E402

ORDER = 60


def role(service: str) -> str:
    policy = json.loads((support.REPO / "iam" / f"{service}.json").read_text())
    return support.ensure_role(f"{service}-role", support.LAMBDA_TRUST, inline={"access": policy})


def deploy() -> None:
    for service, manifest in manifests.load_all().items():
        role_arn = role(service)
        if manifest.legacy:
            result = push.push(service, role_arn)
            support.log(f"{service}: pushed in place (legacy), code {result['code_sha256']}")
        elif not ops.exists(service):
            versions = seed.import_history(service, role_arn)
            support.log(f"{service}: created with its release history, versions {', '.join(versions)}")
        else:
            record = runner.deploy(service)
            support.log(f"{service}: release {record['release_id']} {record['status']}, version {record.get('version')}")
