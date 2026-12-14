"""Running OpenTofu for a stack: the pinned binary, its environment, init, plan, show and apply.

Nothing is written into the repository: OpenTofu's data directory, the variables file, the backend
configuration and the saved plans all live in planectl's work directory (backend.work_dir,
~/.cache/planectl/<repository id>). Providers come from the image's filesystem mirror (TF_CLI_CONFIG_FILE), never
from the network, and must match the stack's .terraform.lock.hcl (-lockfile=readonly).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

from planectl import backend

REQUIRED_VERSION = "1.8.5"
CLI_CONFIG = "/etc/tofu.rc"
_checked: list[str] = []


class TofuError(Exception):
    """OpenTofu failed or is not the pinned version."""


def binary() -> str:
    found = shutil.which("tofu")
    if not found:
        raise TofuError("tofu is not on PATH")
    return found


def check_version() -> None:
    if _checked:
        return
    done = subprocess.run([binary(), "version", "-json"], capture_output=True, text=True)
    try:
        version = json.loads(done.stdout).get("terraform_version")
    except ValueError:
        version = None
    if version != REQUIRED_VERSION:
        raise TofuError(f"OpenTofu {version or '(unknown)'} found at {binary()}; this repository pins {REQUIRED_VERSION}")
    _checked.append(version)


def environment(data_dir: Path) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("TF_CLI_ARGS", "TF_WORKSPACE", "TF_DATA_DIR"))}
    env.update({"TF_DATA_DIR": str(data_dir), "TF_CLI_CONFIG_FILE": CLI_CONFIG, "TF_IN_AUTOMATION": "1",
                "TF_INPUT": "0", "CHECKPOINT_DISABLE": "1", "AWS_EC2_METADATA_DISABLED": "true"})
    return env


def run(directory: Path, data_dir: Path, *args: str, timeout: float | None = 1800) -> subprocess.CompletedProcess:
    return subprocess.run([binary(), f"-chdir={directory}", *args], capture_output=True, text=True,
                          env=environment(data_dir), timeout=timeout)


class StackRun:
    """One stack's OpenTofu working state inside the work directory."""

    def __init__(self, stack, work: Path):
        self.stack = stack
        self.work = work
        self.data_dir = work / "tf" / stack.slug
        self.inputs = work / "inputs" / f"{stack.slug}.json"
        self.planfile = work / "plans" / f"{stack.slug}.tfplan"
        self.plan_json_path = work / "plans" / f"{stack.slug}.json"
        self.key = backend.state_key(stack)

    def tofu(self, *args: str, timeout: float | None = 1800) -> subprocess.CompletedProcess:
        return run(self.stack.path, self.data_dir, *args, timeout=timeout)

    def init(self) -> subprocess.CompletedProcess:
        check_version()
        config = backend.write_backend_file(self.work, self.stack.slug, self.key)
        self.inputs.write_text(json.dumps({"env": self.stack.env, "service": self.stack.service,
                                           "settings": self.stack.settings}, indent=1, sort_keys=True))
        return self.tofu("init", "-input=false", "-no-color", "-lockfile=readonly", "-reconfigure",
                         f"-backend-config={config}")

    def plan(self) -> subprocess.CompletedProcess:
        """`tofu plan -detailed-exitcode`: 0 no changes, 2 changes, 1 error."""
        return self.tofu("plan", "-input=false", "-no-color", "-lock-timeout=60s", "-detailed-exitcode",
                         f"-var-file={self.inputs}", f"-out={self.planfile}")

    def show_json(self) -> dict:
        done = self.tofu("show", "-json", "-no-color", str(self.planfile))
        if done.returncode != 0:
            raise TofuError(first_error(done) or "tofu show -json failed")
        self.plan_json_path.write_text(done.stdout)
        return json.loads(done.stdout)

    def apply(self) -> subprocess.CompletedProcess:
        return self.tofu("apply", "-input=false", "-no-color", "-lock-timeout=60s", str(self.planfile))


def first_error(done: subprocess.CompletedProcess) -> str:
    """The first `Error: ...` line OpenTofu printed (its diagnostics go to stderr)."""
    text = (done.stderr or "") + "\n" + (done.stdout or "")
    lines = [ln.strip() for ln in text.splitlines()]
    for i, line in enumerate(lines):
        if line.startswith("Error:"):
            detail = next((ln for ln in lines[i + 1:] if ln and not ln.startswith(("on ", "with ", "│"))), "")
            message = line[len("Error:"):].strip()
            return f"{message}: {detail}" if detail and len(message) < 60 else message
    tail = [ln for ln in lines if ln]
    return tail[-1] if tail else f"exit {done.returncode}"
