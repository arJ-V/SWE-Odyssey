"""Pieces the report commands share: choosing stacks, finding and reading state objects, AWS clients,
the regions to look in, and where a report may be written.

State objects. A stack's state object is backend.state_key(stack), never a key computed here: the
commands must read exactly the object `plan` and `apply` would use, and must stop where planectl
refuses a stack's state key. `state_objects` groups stacks by key (two stacks can share one, which
`planectl list` shows too) and returns the refused stacks separately, with planectl's message.

Reports. A report of the account holds live values (settings as they run, key ids). It goes to
stdout, or with --json-out to a file outside the repository: the repository describes what we intend
to run, and a copy of what happens to run would be read as such by the next person
(docs/runbooks/planectl-commands.md). `report_path` refuses a path inside it.
"""

from __future__ import annotations

import dataclasses
import json
import os
import re
import sys
import threading
from pathlib import Path

from planectl import REGION, backend
from planectl import stacks as stacks_mod

_lock = threading.Lock()

# Kinds whose names are global in the account: no region in their identity.
GLOBAL_KINDS = {"bucket", "role", "role-policy"}
REGION_LITERAL = re.compile(r'\bregion\s*=\s*"([a-z]{2}(?:-[a-z]+)+-\d)"')


class CommandError(Exception):
    """A report command cannot run as asked (bad arguments, a file it may not write)."""


def say(text: str = "", stream=None) -> None:
    with _lock:
        print(text, file=stream or sys.stdout, flush=True)


# --- stacks ----------------------------------------------------------------------------------------

def select_stacks(repo: Path, names: list[str] | None = None, envs: list[str] | None = None) -> list:
    """Stacks in apply order: those named (<env>/<service>), else every stack of the environments given,
    else every stack."""
    if names:
        chosen = [stacks_mod.find(repo, name) for name in names]
        order = {s.name: i for i, s in enumerate(stacks_mod.discover(repo))}
        return sorted(chosen, key=lambda s: order.get(s.name, len(order)))
    every = stacks_mod.discover(repo)
    if envs:
        known = set(stacks_mod.environment_order(repo)) | {s.env for s in every}
        unknown = [e for e in envs if e not in known]
        if unknown:
            raise CommandError(f"no environment {', '.join(unknown)} (catalog/environments.yaml lists "
                               f"{', '.join(stacks_mod.environment_order(repo))})")
        return [s for s in every if s.env in envs]
    return every


@dataclasses.dataclass
class StateObject:
    """One state object in tp-tfstate and the stacks that use it (normally exactly one)."""
    key: str
    stacks: list

    @property
    def owner(self) -> str:
        """The stack whose own key this is, else the first stack using it."""
        mine = [s for s in self.stacks if backend.own_key(s) == self.key]
        return (mine or self.stacks)[0].name

    @property
    def names(self) -> list[str]:
        return [s.name for s in self.stacks]


def state_objects(stacks: list) -> tuple[list[StateObject], list[tuple[object, str]]]:
    """Group stacks by the state object planectl uses for each (backend.state_key). Returns the state
    objects in the order of their first stack, and the stacks planectl refuses a state key for, with its
    message: their state is not read."""
    by_key: dict[str, StateObject] = {}
    refused = []
    for stack in stacks:
        try:
            key = backend.state_key(stack)
        except stacks_mod.StackError as exc:
            refused.append((stack, str(exc)))
            continue
        by_key.setdefault(key, StateObject(key, [])).stacks.append(stack)
    return list(by_key.values()), refused


def read_state(key: str) -> dict | None:
    """The state object at `key` in tp-tfstate (None when there is none). Tests replace this."""
    from planectl import journal
    return journal.read_json(key)


@dataclasses.dataclass
class Instance:
    """One managed resource instance in a state object."""
    address: str
    type: str
    attributes: dict
    provider: str = ""

    def get(self, name: str, default=None):
        value = self.attributes.get(name)
        return default if value is None else value


def instances(state: dict | None) -> list[Instance]:
    """Managed resource instances of a state document (data sources are not objects anyone owns)."""
    found = []
    for res in (state or {}).get("resources", []):
        if res.get("mode") != "managed":
            continue
        base = (res["module"] + "." if res.get("module") else "") + f"{res['type']}.{res['name']}"
        for inst in res.get("instances", []):
            index = inst.get("index_key")
            if index is None:
                address = base
            elif isinstance(index, str):
                address = f'{base}["{index}"]'
            else:
                address = f"{base}[{index}]"
            found.append(Instance(address, res["type"], inst.get("attributes") or {}, res.get("provider", "")))
    return found


# --- names and regions ------------------------------------------------------------------------------

def arn_region(arn: str | None) -> str | None:
    """The region field of an ARN (arn:aws:<service>:<region>:...), None when it is empty or absent."""
    parts = str(arn or "").split(":")
    return parts[3] or None if len(parts) > 4 and parts[0] == "arn" else None


def arn_name(arn: str | None) -> str:
    """The last part of an ARN's resource: a topic's or a queue's name, a key's id."""
    text = str(arn or "")
    return text.rsplit(":", 1)[-1].rsplit("/", 1)[-1]


def queue_name(url: str) -> str:
    return url.rstrip("/").rsplit("/", 1)[-1]


def identity(kind: str, name: str, region: str | None) -> tuple[str, str, str]:
    """How an object is told apart from every other one in the account: kind, region (empty for the
    kinds whose names are global) and name."""
    return kind, "" if kind in GLOBAL_KINDS else (region or REGION), name


def regions(repo: Path, extra: list[str] | None = None) -> list[str]:
    """The regions to look in: planectl's own, every region a stack's provider block names, and any
    asked for; the house region first."""
    found = {REGION}
    for directory in stacks_mod.stack_dirs(repo):
        for path in stacks_mod.tf_files(directory):
            try:
                found |= set(REGION_LITERAL.findall(path.read_text()))
            except OSError:
                continue
    found |= set(extra or [])
    return [REGION] + sorted(found - {REGION})


# --- AWS --------------------------------------------------------------------------------------------

_clients: dict = {}
_clients_lock = threading.Lock()


def client(service: str, region: str = REGION):
    """A boto3 client for the account (AWS_ENDPOINT_URL, the environment's credentials). Tests replace
    this function."""
    with _clients_lock:
        if (service, region) not in _clients:
            import boto3
            from botocore.config import Config
            config = Config(region_name=region, retries={"max_attempts": 5, "mode": "standard"},
                            connect_timeout=10, read_timeout=60)
            _clients[(service, region)] = boto3.client(service, endpoint_url=os.environ.get("AWS_ENDPOINT_URL"),
                                                       config=config)
        return _clients[(service, region)]


def error_code(exc: Exception) -> str:
    response = getattr(exc, "response", None) or {}
    return str(response.get("Error", {}).get("Code", ""))


def aws_errors() -> tuple:
    """The exceptions an AWS call raises when the account says no or cannot be reached."""
    from botocore.exceptions import BotoCoreError, ClientError
    return ClientError, BotoCoreError


# --- reports ----------------------------------------------------------------------------------------

def entry(func):
    """The `run` a parser calls: func(args, repo) on planectl's repository, a CommandError printed as
    planectl prints its own refusals (exit 1)."""
    def run(args) -> int:
        from planectl import REPO
        try:
            return func(args, REPO)
        except CommandError as exc:
            say(str(exc), sys.stderr)
            return 1
    return run


def report_path(value: str | None, repo: Path, command: str) -> Path | None:
    """The file a --json-out report goes to: refused inside the repository (reports of the account hold
    live values, and the repository describes intent, not what happens to run)."""
    if not value:
        return None
    path = Path(value).expanduser()
    resolved = path.resolve() if path.is_absolute() else (Path.cwd() / path).resolve()
    root = repo.resolve()
    if resolved == root or root in resolved.parents:
        raise CommandError(f"planectl {command}: {value} is inside the repository; reports are written outside "
                           f"it (for example under /tmp or ~/.cache/planectl), see docs/runbooks/planectl-commands.md")
    return resolved


def write_report(path: Path | None, doc) -> None:
    if path is None:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, indent=1, sort_keys=True, default=str) + "\n")
    say(f"planectl: report written to {path}", sys.stderr)


def shown(value) -> str:
    """A value as a report line shows it: JSON for structures, `none` for null."""
    if value is None:
        return "none"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (dict, list)):
        return json.dumps(value, sort_keys=True, separators=(",", ":"))
    return str(value)


def table(rows: list[list[str]], indent: int = 2) -> list[str]:
    """Rows as aligned text columns (the last column is not padded)."""
    if not rows:
        return []
    widths = [max(len(str(r[i])) for r in rows if len(r) > i) for i in range(max(len(r) for r in rows))]
    lines = []
    for row in rows:
        cells = [str(c).ljust(widths[i]) if i < len(row) - 1 else str(c) for i, c in enumerate(row)]
        lines.append(" " * indent + "  ".join(cells).rstrip())
    return lines
