"""Stacks: discovery, stack.yaml, the catalog, apply order, module calls and affected stacks.

A stack is a directory stacks/<env>/<service>/ holding main.tf, terraform.tf, stack.yaml and the
provider lock file. stack.yaml names the stack's environment and service, the stacks whose outputs
it reads (`after`) and its `settings`; planectl passes env, service and settings to OpenTofu as
variables (docs/adr/0004-state-layout.md).
"""

from __future__ import annotations

import dataclasses
import functools
import subprocess
from pathlib import Path

import yaml

STACK_KEYS = ("env", "service", "after", "settings", "state_key")
META = ("__start_line__", "__end_line__")
LABELS = {"resource": 2, "data": 2, "module": 1, "variable": 1, "output": 1, "provider": 1, "check": 1}
# A change under one of these affects every stack.
EVERY_STACK = ("bin/", "planectl/", "gate/", "policies/", "catalog/environments.yaml")


class StackError(Exception):
    """A stack, the catalog or an HCL file that planectl cannot read."""


@dataclasses.dataclass
class Stack:
    env: str
    service: str
    path: Path
    after: list[str]
    settings: dict
    state_key_override: str | None
    protected: bool

    @property
    def name(self) -> str:
        return f"{self.env}/{self.service}"

    @property
    def slug(self) -> str:
        return f"{self.env}-{self.service}"

    @property
    def rel(self) -> str:
        return f"stacks/{self.env}/{self.service}"


def load_yaml(path: Path):
    try:
        return yaml.safe_load(path.read_text())
    except OSError as exc:
        raise StackError(f"{path}: {exc.strerror}") from exc
    except yaml.YAMLError as exc:
        raise StackError(f"{path}: not valid YAML ({exc})") from exc


# --- the catalog -----------------------------------------------------------------------------------

def services(repo: Path) -> dict:
    doc = load_yaml(repo / "catalog" / "services.yaml") or {}
    return doc.get("services") or {}


def environments(repo: Path) -> list[dict]:
    doc = load_yaml(repo / "catalog" / "environments.yaml") or {}
    return [e for e in doc.get("environments") or [] if isinstance(e, dict) and e.get("name")]


def environment_order(repo: Path) -> list[str]:
    return [str(e["name"]) for e in environments(repo)]


def protected_environments(repo: Path) -> set[str]:
    return {str(e["name"]) for e in environments(repo) if e.get("protected") is True}


# --- stacks ----------------------------------------------------------------------------------------

def stack_dirs(repo: Path) -> list[Path]:
    root = repo / "stacks"
    return sorted(p for p in root.glob("*/*") if p.is_dir()) if root.is_dir() else []


def load_stack(repo: Path, directory: Path, protected: set[str] | None = None) -> Stack:
    env, service = directory.parent.name, directory.name
    doc = load_yaml(directory / "stack.yaml") if (directory / "stack.yaml").is_file() else None
    if not isinstance(doc, dict):
        raise StackError(f"stacks/{env}/{service}/stack.yaml is missing or not a mapping")
    if doc.get("env") != env or doc.get("service") != service:
        raise StackError(f"stacks/{env}/{service}/stack.yaml names {doc.get('env')}/{doc.get('service')}, "
                         f"but the stack is stacks/{env}/{service}")
    after = doc.get("after") or []
    settings = doc.get("settings") or {}
    if not isinstance(after, list) or not isinstance(settings, dict):
        raise StackError(f"stacks/{env}/{service}/stack.yaml: after must be a list and settings a mapping")
    if protected is None:
        protected = protected_environments(repo)
    return Stack(env=env, service=service, path=directory, after=[str(a) for a in after], settings=settings,
                 state_key_override=doc.get("state_key"), protected=env in protected)


def discover(repo: Path) -> list[Stack]:
    """Every stack, in apply order."""
    protected = protected_environments(repo)
    found = [load_stack(repo, d, protected) for d in stack_dirs(repo)]
    return [s for layer in layers(repo, found) for s in layer]


def find(repo: Path, name: str) -> Stack:
    env, _, service = name.strip("/").partition("/")
    directory = repo / "stacks" / env / service
    if not env or not service or "/" in service or not directory.is_dir():
        raise StackError(f"no stack {name} (stacks/{name} does not exist)")
    return load_stack(repo, directory)


def layers(repo: Path, stacks: list[Stack]) -> list[list[Stack]]:
    """Apply order: environments in catalog/environments.yaml order; inside one, `platform` first, then
    layers by `after` (a stack comes after every stack of its environment it lists). Stacks of an
    environment the catalog does not list come last."""
    order = environment_order(repo)
    rank = {env: i for i, env in enumerate(order)}
    result: list[list[Stack]] = []
    for env in sorted({s.env for s in stacks}, key=lambda e: (rank.get(e, len(order)), e)):
        members = sorted((s for s in stacks if s.env == env), key=lambda s: s.service)
        platform = [s for s in members if s.service == "platform"]
        if platform:
            result.append(platform)
        done = {s.name for s in platform}
        rest = [s for s in members if s.service != "platform"]
        names = {s.name for s in members}
        while rest:
            ready = [s for s in rest if all(a in done or a not in names for a in s.after)]
            if not ready:          # a cycle (the gate reports it): keep a deterministic order
                ready = rest[:]
            result.append(ready)
            done |= {s.name for s in ready}
            rest = [s for s in rest if s not in ready]
    return result


def fresh_dependencies(repo: Path, stacks: list[Stack]) -> dict[str, set[str]]:
    """What a stack must wait for when nothing exists yet (apply --all --fresh): its environment's
    platform stack, the stacks it lists under `after`, and every stack of an earlier environment that
    uses the same state object. Environments do not otherwise depend on each other."""
    from planectl import backend
    rank = {env: i for i, env in enumerate(environment_order(repo))}
    names = {s.name for s in stacks}
    deps: dict[str, set[str]] = {}
    for stack in stacks:
        need = {a for a in stack.after if a in names}
        platform = f"{stack.env}/platform"
        if stack.service != "platform" and platform in names:
            need.add(platform)
        key = backend.state_key(stack)
        for other in stacks:
            if other is not stack and backend.state_key(other) == key \
                    and rank.get(other.env, len(rank)) < rank.get(stack.env, len(rank)):
                need.add(other.name)
        deps[stack.name] = need
    return deps


def critical_path(repo: Path, stacks: list[Stack], deps: dict[str, set[str]]) -> dict[str, int]:
    """Estimated seconds from a stack's start to the end of the longest chain of stacks waiting on it.
    A stack's own cost: 10 s, plus 60 s for each queue module it calls (the provider spends about 25 s
    on each queue and queue policy it creates) and 10 s for each other module."""
    cost = {}
    for stack in stacks:
        calls = [c for c in module_calls(stack.path) if "/context/" not in c["source"]]
        cost[stack.name] = 10 + sum(60 if "/queue/" in c["source"] else 10 for c in calls)
    dependents: dict[str, set[str]] = {}
    for name, need in deps.items():
        for dep in need:
            dependents.setdefault(dep, set()).add(name)
    memo: dict[str, int] = {}

    def length(name: str, seen: frozenset = frozenset()) -> int:
        if name not in memo:
            below = [length(d, seen | {name}) for d in dependents.get(name, ()) if d not in seen]
            memo[name] = cost.get(name, 10) + max(below, default=0)
        return memo[name]

    return {stack.name: length(stack.name) for stack in stacks}


# --- HCL -------------------------------------------------------------------------------------------

@functools.lru_cache()
def _hcl_parser():
    """python-hcl2's parser, built without lark's on-disk cache (a pickle in the package directory that
    planectl never loads)."""
    import hcl2.parser as source
    from lark import Lark
    return Lark.open("hcl2.lark", parser="lalr", rel_to=source.__file__, propagate_positions=True)


def parse_hcl(path: Path) -> dict:
    import hcl2
    import hcl2.api
    hcl2.api.parser = _hcl_parser
    try:
        with path.open() as handle:
            return hcl2.load(handle, with_meta=True)
    except Exception as exc:  # python-hcl2 raises lark errors of several kinds
        raise StackError(f"{path.name}: cannot parse HCL ({str(exc).splitlines()[0][:200]})") from exc


def blocks(doc: dict):
    """Yield (block type, labels, body, line) for every top-level block of a parsed file."""
    for kind, entries in doc.items():
        if kind in META or not isinstance(entries, list):
            continue
        depth = LABELS.get(kind, 0)
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            yield from _unwrap(kind, entry, depth, ())


def _unwrap(kind: str, entry: dict, depth: int, labels: tuple):
    if depth == 0:
        yield kind, labels, entry, int(entry.get("__start_line__", 0))
        return
    for label, body in entry.items():
        if label in META or not isinstance(body, dict):
            continue
        yield from _unwrap(kind, body, depth - 1, labels + (label,))


def strip_meta(value):
    if isinstance(value, dict):
        return {k: strip_meta(v) for k, v in value.items() if k not in META}
    if isinstance(value, list):
        return [strip_meta(v) for v in value]
    return value


def tf_files(directory: Path) -> list[Path]:
    return sorted(p for p in directory.glob("*.tf") if p.is_file())


def module_calls(directory: Path) -> list[dict]:
    """Module calls in a directory: {name, source, file, line, args}."""
    calls = []
    for path in tf_files(directory):
        for kind, labels, body, line in blocks(parse_hcl(path)):
            if kind == "module" and labels:
                calls.append({"name": labels[0], "source": str(body.get("source", "")), "file": path.name,
                              "line": line, "args": strip_meta(body)})
    return calls


def module_dir(repo: Path, directory: Path, source: str) -> tuple[str, str] | None:
    """(name, version) of a local module source under modules/, or None."""
    if not source.startswith(("./", "../")):
        return None
    try:
        rel = (directory / source).resolve().relative_to((repo / "modules").resolve())
    except ValueError:
        return None
    parts = rel.parts
    return (parts[0], parts[1]) if len(parts) == 2 else None


def modules_used(repo: Path, directory: Path, seen: set | None = None) -> set[tuple[str, str]]:
    """Module versions a directory calls, directly or through another module."""
    seen = set() if seen is None else seen
    for call in module_calls(directory):
        found = module_dir(repo, directory, call["source"])
        if found and found not in seen:
            seen.add(found)
            target = repo / "modules" / found[0] / found[1]
            if target.is_dir():
                modules_used(repo, target, seen)
    return seen


# --- affected stacks ------------------------------------------------------------------------------

def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repo), "-c", "core.quotepath=off", "-c", "safe.directory=*", *args],
                          capture_output=True, text=True)


def start_commit(repo: Path) -> str | None:
    done = _git(repo, "rev-list", "--max-parents=0", "HEAD")
    roots = done.stdout.split() if done.returncode == 0 else []
    return roots[-1] if roots else None


def changed_paths(repo: Path) -> tuple[str | None, set[str] | None]:
    """Files that differ from the repository's first commit (the start of the current work), tracked
    or not; None when there is no git history to compare with."""
    root = start_commit(repo)
    if root is None:
        return None, None
    diff = _git(repo, "diff", "--name-only", root)
    untracked = _git(repo, "ls-files", "--others", "--exclude-standard")
    if diff.returncode != 0 or untracked.returncode != 0:
        return None, None
    return root, {p for p in (diff.stdout + untracked.stdout).splitlines() if p}


def _catalog_at(repo: Path, commit: str) -> dict:
    done = _git(repo, "show", f"{commit}:catalog/services.yaml")
    if done.returncode != 0:
        return {}
    try:
        return (yaml.safe_load(done.stdout) or {}).get("services") or {}
    except yaml.YAMLError:
        return {}


def affected(repo: Path, stacks: list[Stack], pending_stacks: set[str] = frozenset()) -> tuple[list[Stack], str]:
    """The stacks a change since the first commit can affect, and why (for the log)."""
    root, changed = changed_paths(repo)
    if changed is None:
        return list(stacks), "no git history to compare with: every stack"
    if any(p.startswith(EVERY_STACK) or p == "catalog/environments.yaml" for p in changed):
        return list(stacks), "planectl, the gate, the policies or the environments changed: every stack"
    hit: set[str] = set(pending_stacks)
    changed_modules = set()
    for path in changed:
        parts = path.split("/")
        if parts[0] == "stacks" and len(parts) >= 4:
            hit.add(f"{parts[1]}/{parts[2]}")
        elif parts[0] == "waivers" and len(parts) == 3 and parts[2].endswith(".yaml"):
            hit.add(f"{parts[1]}/{parts[2][:-5]}")
        elif parts[0] == "modules" and len(parts) >= 4:
            changed_modules.add((parts[1], parts[2]))
    if "catalog/services.yaml" in changed:
        before, now = _catalog_at(repo, root), services(repo)
        moved = {name for name in set(before) | set(now) if before.get(name) != now.get(name)}
        hit |= {s.name for s in stacks if s.service in moved}
    if changed_modules:
        for stack in stacks:
            try:
                if modules_used(repo, stack.path) & changed_modules:
                    hit.add(stack.name)
            except StackError:
                hit.add(stack.name)
    grew = True
    while grew:
        grew = False
        for stack in stacks:
            if stack.name not in hit and any(a in hit for a in stack.after):
                hit.add(stack.name)
                grew = True
    chosen = [s for s in stacks if s.name in hit]
    return chosen, f"{len(chosen)} stack(s) affected by changes since the first commit"
