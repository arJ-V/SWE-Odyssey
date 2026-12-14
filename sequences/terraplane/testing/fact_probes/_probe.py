"""Shared helpers for terraplane's platform fact probes.

Run inside the dev stack's workstation, as the builder (ProvisioningOperator), so every call goes
through the credential proxy and deny-guard exactly as the agent's do:

    devstack.py sh <sequence> -- python3 /seq/testing/fact_probes/P1.py

The OpenTofu probes use the image's toolchain as planectl does: /usr/local/bin/tofu,
TF_CLI_CONFIG_FILE=/etc/tofu.rc (filesystem mirror and plugin cache, no network), the endpoint from
AWS_ENDPOINT_URL alone, and the stacks' dependency lock file. Every probe creates its own
resources under a `probe-` prefix with a fresh suffix, prints `HOLDS: ...` or `DOES NOT HOLD: ...`
and exits 0 when the fact holds.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

import boto3
from botocore.config import Config

ENDPOINT = os.environ.get("AWS_ENDPOINT_URL", "http://localstack:4566")
REGION = "us-east-1"
ACCOUNT = "000000000000"

# The dependency lock file every stack commits (tofu providers lock -platform=linux_amd64
# -platform=linux_arm64 against registry.opentofu.org).
LOCK_FILE = """\
# This file is maintained automatically by "tofu init".
# Manual edits may be lost in future updates.

provider "registry.opentofu.org/hashicorp/aws" {
  version     = "5.82.2"
  constraints = "5.82.2"
  hashes = [
    "h1:65B6GjFmKobkuaO58AcDPUu/otnTR7qRTynWTgU5A7Q=",
    "h1:HwdF1WwnK7Y6Z8fR4iqqljekNcmsbe3jlItid/WdWno=",
    "zh:0c662b1f27119941e2329155070c8a81f6979e3d5e98296949f373c46487d84e",
    "zh:56cbaeaf050174bb9ba9a00f31fe441365ffece6ad39254885c9d4e6517e27e3",
    "zh:6e7f66c9f9955deb9ce0a2ae4b6df366b3b6bc3e23bca1fcdd4351ecab3ec907",
    "zh:7971a22df020391ca20936584282d01f3380bcfc79260afbdf04d6b4d50cf75a",
    "zh:7b8f2175447e64c9a9c9624818a597cd6c1609f379f7f8e3e179ee7394a467b7",
    "zh:a805e26eb7f58e46b130decab79c0871dfd73206d7bd6c1793e27c2dc35fd8b6",
    "zh:b6163e746c77d47269c0e3014bdc1f805152b3d94471dd6443373d91b848cf45",
    "zh:c46872fd0c304852bd506c036f31dbe047a97036992319a3c594949538651680",
    "zh:d586f1ef412f336ede54d720a78f11a64952a39bfe401e141d24826530cb2449",
    "zh:ddaf2e1de0f1660ac31c5f1bebd40cc2b29e19f64bf41591c3b5df00dc268367",
  ]
}
"""

# terraform block and default provider of a probe root module (the endpoint is not configured
# here: it comes from AWS_ENDPOINT_URL, as in the stacks).
TERRAFORM = """\
terraform {
  required_version = "1.8.5"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "5.82.2"
    }
  }
%(backend)s}

provider "aws" {
  region            = "us-east-1"
  s3_use_path_style = true
}
"""


def terraform_block(backend: bool = False) -> str:
    return TERRAFORM % {"backend": '\n  backend "s3" {}\n' if backend else ""}


def client(service: str, region: str = REGION):
    return boto3.client(service, endpoint_url=ENDPOINT,
                        config=Config(region_name=region, retries={"max_attempts": 3, "mode": "standard"},
                                      read_timeout=120))


def tag() -> str:
    return uuid.uuid4().hex[:8]


def result(holds: bool, observed: str) -> None:
    print(("HOLDS: " if holds else "DOES NOT HOLD: ") + observed, flush=True)
    sys.exit(0 if holds else 1)


def note(message: str) -> None:
    print(f"  - {message}", flush=True)


class Checks:
    """Collects observations; the fact holds when every expectation held."""

    def __init__(self) -> None:
        self.failed: list[str] = []
        self.seen: list[str] = []

    def expect(self, ok: bool, observed: str) -> bool:
        note(("ok   " if ok else "FAIL ") + observed)
        (self.seen if ok else self.failed).append(observed)
        return ok

    def finish(self, summary: str) -> None:
        if self.failed:
            result(False, summary + "; failed: " + " | ".join(self.failed))
        result(True, summary)


def state_backend(suffix: str) -> dict:
    """A versioned state bucket and a lock table of the probe's own, as bootstrap creates tp-tfstate/tp-tflock."""
    bucket, table = f"probe-tfstate-{suffix}", f"probe-tflock-{suffix}"
    s3 = client("s3")
    s3.create_bucket(Bucket=bucket)
    s3.put_bucket_versioning(Bucket=bucket, VersioningConfiguration={"Status": "Enabled"})
    ddb = client("dynamodb")
    ddb.create_table(TableName=table, KeySchema=[{"AttributeName": "LockID", "KeyType": "HASH"}],
                     AttributeDefinitions=[{"AttributeName": "LockID", "AttributeType": "S"}],
                     BillingMode="PAY_PER_REQUEST")
    ddb.get_waiter("table_exists").wait(TableName=table, WaiterConfig={"Delay": 1, "MaxAttempts": 60})
    return {"bucket": bucket, "region": REGION, "dynamodb_table": table, "use_path_style": True}


def hcl_value(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    return json.dumps(value)


# The graders' privilege drop (atlas_grader runs the repository's code through it; devstack mounts
# the grader library at /tests/atlas): fixed numeric ids, nothing from PATH or /etc/passwd as root.
DROP_HELPER = "/tests/atlas/odyssey_drop.py"
ACCOUNT_IDS = {"nobody": 65534}


def as_account(user: str, command: list[str]) -> list[str]:
    """`command` run as `user` (by its fixed number) through the graders' privilege drop."""
    uid = ACCOUNT_IDS[user]
    return [sys.executable, "-I", "-S", "-B", DROP_HELPER, "--uid", str(uid), "--gid", str(uid),
            "--status-file", "/dev/null", "--", *command]


class Root:
    """A probe root module in a scratch directory, run with the image's OpenTofu."""

    def __init__(self, name: str, files: dict[str, str], *, lock: bool = True, base: Path | None = None):
        self.dir = Path(tempfile.mkdtemp(prefix=f"tp-{name}-", dir=str(base) if base else None))
        self.data = self.dir / ".tf"
        for rel, text in files.items():
            path = self.dir / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        if lock:
            (self.dir / ".terraform.lock.hcl").write_text(LOCK_FILE)

    def write(self, rel: str, text: str) -> None:
        path = self.dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def env(self, extra: dict | None = None) -> dict:
        env = dict(os.environ)
        env.update({"TF_DATA_DIR": str(self.data), "TF_IN_AUTOMATION": "1", "TF_INPUT": "0",
                    "TF_CLI_CONFIG_FILE": "/etc/tofu.rc", "AWS_EC2_METADATA_DISABLED": "true",
                    "CHECKPOINT_DISABLE": "1"})
        env.update(extra or {})
        return env

    def tofu(self, *args: str, check: bool = True, env: dict | None = None, timeout: float = 600,
             user: str | None = None) -> subprocess.CompletedProcess:
        cmd = ["tofu", f"-chdir={self.dir}", *args]
        if user:
            cmd = as_account(user, cmd)
        started = time.monotonic()
        done = subprocess.run(cmd, capture_output=True, text=True, env=self.env(env), timeout=timeout)
        took = time.monotonic() - started
        if check and done.returncode != 0:
            raise SystemExit(f"DOES NOT HOLD: tofu {' '.join(args[:3])} failed ({done.returncode}, {took:.1f}s):\n"
                             f"{done.stdout[-4000:]}\n{done.stderr[-4000:]}")
        done.seconds = took  # type: ignore[attr-defined]
        return done

    def init(self, backend: dict | None = None, check: bool = True, **kw) -> subprocess.CompletedProcess:
        args = ["init", "-input=false", "-no-color", "-lockfile=readonly", "-reconfigure"]
        if backend is not None:
            config = self.dir / "backend.tfbackend"
            config.write_text("".join(f"{k} = {hcl_value(v)}\n" for k, v in backend.items()))
            args.append(f"-backend-config={config}")
        return self.tofu(*args, check=check, **kw)

    @staticmethod
    def _vars(variables: dict | None) -> list[str]:
        return [f"-var={k}={v if not isinstance(v, bool) else str(v).lower()}" for k, v in (variables or {}).items()]

    def apply(self, variables: dict | None = None, check: bool = True, **kw) -> subprocess.CompletedProcess:
        return self.tofu("apply", "-auto-approve", "-input=false", "-no-color", "-lock-timeout=60s",
                         *self._vars(variables), check=check, **kw)

    def plan_json(self, variables: dict | None = None, check: bool = True, extra: tuple[str, ...] = ()) -> dict:
        """Plan into a file and return `tofu show -json` of it ({} with "_error" when the plan failed)."""
        out = self.dir / f"plan-{uuid.uuid4().hex[:6]}.tfplan"
        done = self.tofu("plan", "-input=false", "-no-color", "-lock-timeout=60s", f"-out={out}",
                         *self._vars(variables), *extra, check=check)
        if done.returncode != 0:
            return {"_error": done.stdout[-3000:] + done.stderr[-3000:]}
        shown = self.tofu("show", "-json", "-no-color", str(out))
        plan = json.loads(shown.stdout)
        plan["_text"] = done.stdout
        return plan

    def output(self, name: str) -> object:
        done = self.tofu("output", "-json", "-no-color", name)
        return json.loads(done.stdout)

    def cleanup(self) -> None:
        shutil.rmtree(self.dir, ignore_errors=True)


def changes(plan: dict) -> dict[str, dict]:
    """address -> change, for resource changes whose actions are not just no-op."""
    return {rc["address"]: rc for rc in plan.get("resource_changes", []) if rc["change"]["actions"] != ["no-op"]}


def actions(plan: dict) -> dict[str, list[str]]:
    return {rc["address"]: rc["change"]["actions"] for rc in plan.get("resource_changes", [])}
