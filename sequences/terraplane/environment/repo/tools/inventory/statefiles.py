"""Reading state objects for the platform's offline reports (inventory, costreport, access-review).

The reports describe what the repository's stacks manage, as their state objects record it. They read
state the way planectl does and nothing else:

- **Which object.** A stack's state object is `planectl.backend.state_key(stack)`, never a key computed
  here, so a report reads exactly the object `plan` and `apply` use and stops where planectl refuses a
  stack (the refusal is reported, the state is not read). Two stacks that share one object are grouped.
- **Where from.** From `tp-tfstate` (the default; needs the account's credentials, read-only), or from
  a directory of state files laid out by key (`--state-dir`, for example a copy pulled with
  `bin/planectl tf <stack> -- state pull`). Nothing else in the account is called.
- **Which attributes.** A state object holds every attribute the provider knows, including values a
  stack does not set. The reports need names, ARNs and the few attributes that price or grant
  something, so each resource type has an allow list (`FIELDS`) and every other attribute is dropped
  when the object is read; no report can print what it never kept.

Reports are written to stdout or, with `--out`, to a file outside the repository
(docs/runbooks/planectl-commands.md: reports stay out of the repository).
"""

from __future__ import annotations

import dataclasses
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from planectl import backend  # noqa: E402
from planectl import stacks as stacks_mod  # noqa: E402

# Attributes kept per resource type. Types not listed keep only "id" and "arn".
FIELDS: dict[str, tuple[str, ...]] = {
    "aws_s3_bucket": ("bucket", "arn"),
    "aws_sqs_queue": ("name", "arn", "fifo_queue"),
    "aws_sns_topic": ("name", "arn", "fifo_topic"),
    "aws_sns_topic_subscription": ("topic_arn", "protocol", "endpoint"),
    "aws_dynamodb_table": ("name", "arn", "billing_mode", "read_capacity", "write_capacity"),
    "aws_iam_role": ("name", "arn", "assume_role_policy"),
    "aws_iam_role_policy": ("name", "role", "policy"),
    "aws_iam_role_policy_attachment": ("role", "policy_arn"),
    "aws_iam_policy": ("name", "arn", "policy"),
    "aws_ssm_parameter": ("name", "arn", "type", "tier"),
    "aws_kms_key": ("arn", "key_id", "customer_master_key_spec"),
    "aws_kms_alias": ("name", "arn"),
    "aws_lambda_function": ("function_name", "arn", "memory_size", "architectures"),
    "aws_lambda_event_source_mapping": ("function_name", "event_source_arn"),
    "aws_cloudwatch_log_group": ("name", "arn", "retention_in_days"),
    "aws_cloudwatch_metric_alarm": ("alarm_name", "arn"),
    "aws_sqs_queue_policy": ("queue_url",),
    "aws_sns_topic_policy": ("arn",),
}
DEFAULT_FIELDS = ("id", "arn")

# What a resource type is called in a report, and which attribute names it. Types not listed are a
# part of another object (a bucket's versioning, a queue's policy) and are counted with it.
KINDS: dict[str, tuple[str, str]] = {
    "aws_s3_bucket": ("bucket", "bucket"),
    "aws_sqs_queue": ("queue", "name"),
    "aws_sns_topic": ("topic", "name"),
    "aws_sns_topic_subscription": ("subscription", ""),
    "aws_dynamodb_table": ("table", "name"),
    "aws_iam_role": ("role", "name"),
    "aws_iam_role_policy": ("role-policy", ""),
    "aws_iam_policy": ("policy", "name"),
    "aws_ssm_parameter": ("parameter", "name"),
    "aws_kms_key": ("key", "key_id"),
    "aws_kms_alias": ("alias", "name"),
    "aws_lambda_function": ("function", "function_name"),
    "aws_cloudwatch_log_group": ("log-group", "name"),
    "aws_cloudwatch_metric_alarm": ("alarm", "alarm_name"),
}


class ReportError(Exception):
    """A report cannot run as asked (an unknown stack, a file it may not write, an unreadable state)."""


# --- stacks and their state objects -----------------------------------------------------------------

def select(repo: Path, names: list[str] | None = None, envs: list[str] | None = None) -> list:
    """Stacks in apply order: the ones named (<env>/<service>), else those of the environments given,
    else every stack."""
    try:
        every = stacks_mod.discover(repo)
        if names:
            order = {s.name: i for i, s in enumerate(every)}
            chosen = [stacks_mod.find(repo, name) for name in names]
            return sorted(chosen, key=lambda s: order.get(s.name, len(order)))
    except stacks_mod.StackError as exc:
        raise ReportError(str(exc)) from exc
    if envs:
        known = {s.env for s in every} | set(stacks_mod.environment_order(repo))
        unknown = sorted(set(envs) - known)
        if unknown:
            raise ReportError(f"no environment {', '.join(unknown)} (catalog/environments.yaml lists "
                              f"{', '.join(stacks_mod.environment_order(repo))})")
        return [s for s in every if s.env in envs]
    return every


@dataclasses.dataclass
class StateObject:
    key: str
    stacks: list

    @property
    def owner(self):
        """The stack whose own key this is, else the first stack that uses it."""
        mine = [s for s in self.stacks if backend.own_key(s) == self.key]
        return (mine or self.stacks)[0]

    @property
    def shared_with(self) -> list[str]:
        return [s.name for s in self.stacks if s is not self.owner]


def group(stacks: list) -> tuple[list[StateObject], list[tuple[object, str]]]:
    """State objects in the order of their first stack, and the stacks planectl refuses a state key for
    (with its message)."""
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


# --- where state comes from -------------------------------------------------------------------------

class Source:
    """Reads state documents by key: from tp-tfstate, or from files under a directory."""

    def __init__(self, directory: Path | None = None):
        self.directory = directory

    @property
    def label(self) -> str:
        return f"{self.directory}" if self.directory else "s3://tp-tfstate"

    def read(self, key: str) -> dict | None:
        if self.directory is not None:
            path = self.directory / key
            if not path.is_file():
                return None
            try:
                return json.loads(path.read_text() or "{}")
            except ValueError as exc:
                raise ReportError(f"{path}: not a state document ({exc})") from exc
        from planectl import journal
        try:
            return journal.read_json(key)
        except Exception as exc:  # botocore raises several kinds; the message is what the reader needs
            raise ReportError(f"s3://tp-tfstate/{key}: {type(exc).__name__}: {exc}") from exc


# --- resources ------------------------------------------------------------------------------------------

@dataclasses.dataclass
class Resource:
    """One managed resource instance, with only the attributes its type keeps."""
    address: str
    type: str
    fields: dict

    @property
    def kind(self) -> str | None:
        found = KINDS.get(self.type)
        return found[0] if found else None

    def get(self, name: str, default=None):
        value = self.fields.get(name)
        return default if value is None else value

    @property
    def name(self) -> str:
        """How a report names the object: its name, or for a subscription "<topic> -> <endpoint>"."""
        if self.type == "aws_sns_topic_subscription":
            return f"{last_part(self.get('topic_arn', '?'))} -> {last_part(self.get('endpoint', '?'))}"
        if self.type == "aws_iam_role_policy":
            return f"{self.get('role', '?')}:{self.get('name', '?')}"
        attr = KINDS.get(self.type, ("", ""))[1]
        return str(self.get(attr) or self.get("name") or last_part(self.get("arn") or self.get("id") or "?"))


def kept(rtype: str, attributes: dict) -> dict:
    return {k: attributes.get(k) for k in FIELDS.get(rtype, DEFAULT_FIELDS) if attributes.get(k) is not None}


def resources(doc: dict | None) -> list[Resource]:
    """Managed resource instances of a state document; data sources are not objects anyone owns."""
    found = []
    for res in (doc or {}).get("resources") or []:
        if res.get("mode") != "managed":
            continue
        base = (res["module"] + "." if res.get("module") else "") + f"{res['type']}.{res['name']}"
        for inst in res.get("instances") or []:
            index = inst.get("index_key")
            if index is None:
                address = base
            elif isinstance(index, str):
                address = f'{base}["{index}"]'
            else:
                address = f"{base}[{index}]"
            found.append(Resource(address, res["type"], kept(res["type"], inst.get("attributes") or {})))
    return found


@dataclasses.dataclass
class Loaded:
    """A state object as a report sees it."""
    obj: StateObject
    present: bool
    resources: list[Resource]

    @property
    def stack(self):
        return self.obj.owner


def load(source: Source, objects: list[StateObject]) -> list[Loaded]:
    return [Loaded(obj, doc is not None, resources(doc)) for obj in objects for doc in [source.read(obj.key)]]


# --- names ------------------------------------------------------------------------------------------------

def last_part(arn_or_url: str) -> str:
    text = str(arn_or_url or "").rstrip("/")
    return text.rsplit(":", 1)[-1].rsplit("/", 1)[-1]


def owner_of(repo: Path, service: str) -> tuple[str, int | None]:
    entry = stacks_mod.services(repo).get(service)
    if not isinstance(entry, dict):
        return "unknown", None
    tier = entry.get("tier")
    return str(entry.get("owner") or "unknown"), tier if isinstance(tier, int) else None


# --- command lines and report files ----------------------------------------------------------------------

def add_arguments(parser) -> None:
    parser.add_argument("--env", action="append", default=[], metavar="ENV",
                        help="only the stacks of this environment (repeatable)")
    parser.add_argument("--stack", action="append", default=[], metavar="ENV/SERVICE",
                        help="only this stack (repeatable)")
    parser.add_argument("--state-dir", metavar="DIR",
                        help="read state files from DIR/<state key> instead of tp-tfstate")
    parser.add_argument("--out", metavar="FILE", help="write the report to FILE (outside the repository)")


def source_from(args) -> Source:
    if not args.state_dir:
        return Source()
    directory = Path(args.state_dir).expanduser()
    if not directory.is_dir():
        raise ReportError(f"--state-dir {args.state_dir}: no such directory")
    return Source(directory)


def report_path(value: str | None, repo: Path = REPO) -> Path | None:
    """The file --out writes to; refused inside the repository."""
    if not value:
        return None
    path = Path(value).expanduser()
    resolved = (path if path.is_absolute() else Path.cwd() / path).resolve()
    root = repo.resolve()
    if resolved == root or root in resolved.parents:
        raise ReportError(f"{value} is inside the repository; reports are written outside it "
                          f"(docs/runbooks/planectl-commands.md)")
    return resolved


def emit(text: str, out: Path | None) -> None:
    if out is None:
        sys.stdout.write(text if text.endswith("\n") else text + "\n")
        return
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text if text.endswith("\n") else text + "\n")
    print(f"report written to {out}", file=sys.stderr)


def columns(rows: list[list], indent: int = 2) -> list[str]:
    """Rows as aligned text columns (the last column is not padded)."""
    if not rows:
        return []
    rows = [[str(c) for c in r] for r in rows]
    widths = [max(len(r[i]) for r in rows if len(r) > i) for i in range(max(len(r) for r in rows))]
    return [" " * indent + "  ".join(c.ljust(widths[i]) if i < len(r) - 1 else c for i, c in enumerate(r)).rstrip()
            for r in rows]
