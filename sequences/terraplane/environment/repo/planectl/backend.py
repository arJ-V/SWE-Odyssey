"""Where a stack's state lives, and planectl's work directory.

Every stack's state is the object <env>/<service>/terraform.tfstate in the tp-tfstate bucket,
locked in the tp-tflock table. planectl writes the backend configuration for `tofu init`; a stack's
own `backend "s3" {}` block stays empty (docs/adr/0004-state-layout.md). A stack.yaml may still name
a `state_key`: stacks migrated from the old tfwrap wrapper kept their state where it was.
"""

from __future__ import annotations

import hashlib
import os
import tempfile
from pathlib import Path

from planectl import HISTORY_KEY, LOCK_TABLE, PROVENANCE_PREFIX, REGION, STATE_BUCKET


def own_key(stack) -> str:
    return f"{stack.env}/{stack.service}/terraform.tfstate"


def state_key(stack) -> str:
    return stack.state_key_override or own_key(stack)


def state_url(stack) -> str:
    return f"s3://{STATE_BUCKET}/{state_key(stack)}"


def provenance_key(key: str) -> str:
    """The provenance record of a state object: _planectl/provenance/<env>/<service>.json."""
    stem = key[:-len("/terraform.tfstate")] if key.endswith("/terraform.tfstate") else key
    return f"{PROVENANCE_PREFIX}{stem}.json"


def history_key() -> str:
    return HISTORY_KEY


def work_dir(repo: Path) -> Path:
    """$HOME/.cache/planectl/<repository id>: OpenTofu's data directories, saved plans and their JSON,
    the generated backend and variable files. Nothing is written into the repository."""
    home = Path(os.environ.get("HOME") or tempfile.gettempdir())
    work = home / ".cache" / "planectl" / hashlib.sha256(str(repo.resolve()).encode()).hexdigest()[:12]
    for sub in ("tf", "plans", "inputs", "backend", "scratch"):
        (work / sub).mkdir(parents=True, exist_ok=True)
    return work


def backend_config(key: str) -> dict:
    return {"bucket": STATE_BUCKET, "key": key, "region": REGION, "dynamodb_table": LOCK_TABLE,
            "use_path_style": True}


def write_backend_file(work: Path, name: str, key: str) -> Path:
    path = work / "backend" / f"{name}.tfbackend"
    lines = []
    for field, value in backend_config(key).items():
        rendered = "true" if value is True else f'"{value}"'
        lines.append(f"{field} = {rendered}\n")
    path.write_text("".join(lines))
    return path
