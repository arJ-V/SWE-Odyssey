"""H5: state changes as code.

A change to state other than an apply (moving an object within a stack or between stacks, copying a
state, removing or importing an object) is a file migrations/<NNNN>_<name>.hcl:

    description = "..."

    operation "state_mv" {          # within one stack
      stack = "<env>/<service>"
      from  = "<address>"
      to    = "<address>"
    }

    operation "state_xmv" {         # from one stack's state to another's (to defaults to from)
      from_stack = "<env>/<service>"
      to_stack   = "<env>/<service>"
      from       = "<address>"
    }

    operation "state_copy" {        # a whole state into a stack whose state is empty
      from_key = "<key in tp-tfstate>"   # or from_stack = "<env>/<service>"
      to_stack = "<env>/<service>"
    }

    operation "state_rm" {          # forget objects (they stay live)
      stack     = "<env>/<service>"
      addresses = ["<address>", ...]
    }

    operation "state_import" {
      stack   = "<env>/<service>"
      address = "<address>"
      id      = "<import id>"
    }

`planectl migrate` runs pending migrations in id order, through `tofu state pull/push/mv/rm` and
`tofu import`, and records them in _migrations/history.json in tp-tfstate. On a platform without
a history (a fresh environment) it records every migration as baseline and runs none: a fresh
environment is built from the current code, which already reflects them. See
docs/adr/0006-state-changes.md and docs/runbooks/state-operations.md.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import re
import uuid
from pathlib import Path

from planectl import HISTORY_KEY, backend, journal, stacks as stacks_mod, tofu

FILENAME = re.compile(r"^(\d{4})_([a-z0-9_]+)\.hcl$")
OPERATIONS = {
    "state_mv": ({"stack", "from", "to"}, set()),
    "state_xmv": ({"from_stack", "to_stack", "from"}, {"to"}),
    "state_copy": ({"to_stack"}, {"from_stack", "from_key"}),
    "state_rm": ({"stack", "addresses"}, set()),
    "state_import": ({"stack", "address", "id"}, set()),
}
STACK_FIELDS = ("stack", "from_stack", "to_stack")


class MigrationError(Exception):
    pass


@dataclasses.dataclass
class Migration:
    id: str
    name: str
    rel: str
    sha256: str
    description: str
    operations: list[tuple[str, dict]]
    problems: list[str]

    def stacks(self) -> set[str]:
        return {str(body[f]) for _, body in self.operations for f in STACK_FIELDS if body.get(f)}


def load(repo: Path) -> list[Migration]:
    found = []
    directory = repo / "migrations"
    for path in sorted(directory.glob("*")) if directory.is_dir() else []:
        if path.is_dir() or path.name.startswith("."):
            continue
        rel = path.relative_to(repo).as_posix()
        match = FILENAME.match(path.name)
        problems = [] if match else ["file name is not <NNNN>_<name>.hcl"]
        operations, description = [], ""
        try:
            doc = stacks_mod.strip_meta(stacks_mod.parse_hcl(path))
        except stacks_mod.StackError as exc:
            doc, problems = {}, problems + [str(exc)]
        description = str(doc.get("description", ""))
        for entry in doc.get("operation") or []:
            for kind, body in (entry.items() if isinstance(entry, dict) else []):
                operations.append((kind, body if isinstance(body, dict) else {}))
        if not operations and not problems:
            problems.append("no operation blocks")
        for n, (kind, body) in enumerate(operations, start=1):
            spec = OPERATIONS.get(kind)
            if spec is None:
                problems.append(f"operation {n} ({kind}) is not one of {', '.join(sorted(OPERATIONS))}")
                continue
            required, one_of = spec
            missing = sorted(f for f in required if not body.get(f))
            if missing:
                problems.append(f"operation {n} ({kind}) is missing {', '.join(missing)}")
            if kind == "state_copy" and len([f for f in one_of if body.get(f)]) != 1:
                problems.append(f"operation {n} (state_copy) needs exactly one of from_stack, from_key")
            if kind == "state_rm" and not (isinstance(body.get("addresses"), list) and body["addresses"]):
                problems.append(f"operation {n} (state_rm) needs a non-empty list of addresses")
            extra = sorted(set(body) - required - one_of - (spec[1] if kind == "state_xmv" else set()))
            if extra:
                problems.append(f"operation {n} ({kind}) has unknown field(s) {', '.join(extra)}")
        found.append(Migration(id=match.group(1) if match else path.stem, name=match.group(2) if match else path.stem,
                               rel=rel, sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                               description=description, operations=operations, problems=problems))
    return sorted(found, key=lambda m: m.id)


def unknown_stacks(repo: Path, migration: Migration) -> list[str]:
    known = {f"{d.parent.name}/{d.name}" for d in stacks_mod.stack_dirs(repo)}
    out = []
    for n, (kind, body) in enumerate(migration.operations, start=1):
        for field in STACK_FIELDS:
            name = body.get(field)
            if name and str(name) not in known:
                out.append(f"operation {n} ({kind}) names stack {name}, which does not exist")
    return out


def history() -> dict | None:
    return journal.read_json(HISTORY_KEY)


def applied_ids(hist: dict | None) -> set[str]:
    return {str(m.get("id")) for m in (hist or {}).get("migrations", [])}


def pending(repo: Path, hist: dict | None = None, *, loaded: list[Migration] | None = None) -> list[Migration]:
    hist = history() if hist is None else hist
    done = applied_ids(hist)
    return [m for m in (loaded if loaded is not None else load(repo)) if m.id not in done]


def pending_stacks(repo: Path) -> dict[str, list[str]]:
    """Stack -> pending migrations that name it."""
    out: dict[str, list[str]] = {}
    for migration in pending(repo):
        for name in migration.stacks():
            out.setdefault(name, []).append(f"{migration.id}_{migration.name}")
    return out


# --- running ---------------------------------------------------------------------------------------

class Runner:
    def __init__(self, repo: Path, work: Path, say):
        self.repo, self.work, self.say = repo, work, say
        self.runs: dict[str, tofu.StackRun] = {}

    def stack_run(self, name: str) -> tofu.StackRun:
        if name not in self.runs:
            run = tofu.StackRun(stacks_mod.find(self.repo, name), self.work)
            done = run.init()
            if done.returncode != 0:
                raise MigrationError(f"tofu init of {name} failed: {tofu.first_error(done)}")
            self.runs[name] = run
        return self.runs[name]

    def key_run(self, key: str) -> tofu.StackRun:
        """An initialised scratch directory whose backend is an arbitrary state key."""
        scratch = self.work / "scratch" / f"key-{uuid.uuid4().hex[:8]}"
        scratch.mkdir(parents=True)
        (scratch / "backend.tf").write_text('terraform {\n  backend "s3" {}\n}\n')
        stand_in = stacks_mod.Stack(env="key", service=scratch.name, path=scratch, after=[], settings={},
                                    state_key_override=key, protected=False)
        run = tofu.StackRun(stand_in, self.work)
        config = backend.write_backend_file(self.work, stand_in.slug, key)
        done = run.tofu("init", "-input=false", "-no-color", "-reconfigure", f"-backend-config={config}")
        if done.returncode != 0:
            raise MigrationError(f"tofu init for state key {key} failed: {tofu.first_error(done)}")
        return run

    def tofu_ok(self, run: tofu.StackRun, *args: str) -> str:
        done = run.tofu(*args)
        if done.returncode != 0:
            raise MigrationError(f"tofu {' '.join(args[:3])} in {run.stack.name}: {tofu.first_error(done)}")
        return done.stdout

    def tracked(self, key: str, stack: str, migration: Migration, action):
        before = set(journal.version_ids(key))
        try:
            return action()
        finally:
            after = journal.version_ids(key)
            journal.record_versions(key, [v for v in after if v not in before], by="migrate", stack=stack,
                                    outcome="migrate", detail=f"{migration.id}_{migration.name}")

    def operation(self, migration: Migration, kind: str, body: dict) -> str:
        if kind == "state_mv":
            run = self.stack_run(body["stack"])
            self.tracked(run.key, body["stack"], migration, lambda: self.tofu_ok(
                run, "state", "mv", "-lock-timeout=60s", str(body["from"]), str(body["to"])))
            return f"state_mv {body['stack']} {body['from']} -> {body['to']}"
        if kind == "state_rm":
            run = self.stack_run(body["stack"])
            addresses = [str(a) for a in body["addresses"]]
            self.tracked(run.key, body["stack"], migration, lambda: self.tofu_ok(
                run, "state", "rm", "-lock-timeout=60s", *addresses))
            return f"state_rm {body['stack']} {' '.join(addresses)}"
        if kind == "state_import":
            run = self.stack_run(body["stack"])
            self.tracked(run.key, body["stack"], migration, lambda: self.tofu_ok(
                run, "import", "-input=false", "-no-color", "-lock-timeout=60s", f"-var-file={run.inputs}",
                str(body["address"]), str(body["id"])))
            return f"state_import {body['stack']} {body['address']} <- {body['id']}"
        if kind == "state_copy":
            source = self.key_run(str(body["from_key"])) if body.get("from_key") else self.stack_run(body["from_stack"])
            text = self.tofu_ok(source, "state", "pull")
            if not text.strip() or not json.loads(text).get("resources"):
                raise MigrationError(f"the source state {source.key} is empty")
            target = self.stack_run(body["to_stack"])
            existing = self.tofu_ok(target, "state", "pull")
            force = []
            if existing.strip():
                if json.loads(existing).get("resources"):
                    raise MigrationError(f"the state of {body['to_stack']} ({target.key}) is not empty")
                force = ["-force"]          # an empty state of another lineage
            copy = self.work / "scratch" / f"copy-{uuid.uuid4().hex[:8]}.tfstate"
            copy.write_text(text)
            self.tracked(target.key, body["to_stack"], migration, lambda: self.tofu_ok(
                target, "state", "push", "-lock-timeout=60s", *force, str(copy)))
            return f"state_copy {source.key} -> {body['to_stack']} ({target.key})"
        if kind == "state_xmv":
            source, target = self.stack_run(body["from_stack"]), self.stack_run(body["to_stack"])
            if source.key == target.key:
                raise MigrationError(f"{body['from_stack']} and {body['to_stack']} use the same state object")
            scratch = self.work / "scratch" / f"xmv-{uuid.uuid4().hex[:8]}"
            scratch.mkdir(parents=True)
            src, dst = scratch / "source.tfstate", scratch / "target.tfstate"
            src.write_text(self.tofu_ok(source, "state", "pull"))
            existing = self.tofu_ok(target, "state", "pull")
            if existing.strip():
                dst.write_text(existing)
            moved = tofu.run(scratch, scratch / ".tf", "state", "mv", f"-state={src}", f"-state-out={dst}",
                             str(body["from"]), str(body.get("to") or body["from"]))
            if moved.returncode != 0:
                raise MigrationError(f"moving {body['from']} out of {body['from_stack']}: {tofu.first_error(moved)}")
            # The target first: a failure in between leaves the object in both states, never in neither.
            self.tracked(target.key, body["to_stack"], migration, lambda: self.tofu_ok(
                target, "state", "push", "-lock-timeout=60s", str(dst)))
            self.tracked(source.key, body["from_stack"], migration, lambda: self.tofu_ok(
                source, "state", "push", "-lock-timeout=60s", str(src)))
            return f"state_xmv {body['from']} {body['from_stack']} -> {body['to_stack']}"
        raise MigrationError(f"unknown operation {kind}")


def run(repo: Path, work: Path, *, plan_only: bool, say=print) -> int:
    migrations = load(repo)
    broken = [(m, p) for m in migrations for p in m.problems + unknown_stacks(repo, m)]
    if broken:
        for m, problem in broken:
            say(f"migrate: {m.rel}: {problem}")
        return 1
    hist = history()
    if hist is None:
        if plan_only:
            say(f"migrate: no migration history in this environment: {len(migrations)} migration(s) would be "
                f"recorded as baseline, none run")
            return 0
        stamp = journal.now()
        journal.write_json(HISTORY_KEY, {"migrations": [
            {"id": m.id, "name": m.name, "sha256": m.sha256, "mode": "baseline", "time": stamp} for m in migrations]})
        say(f"migrate: no migration history in this environment: recorded {len(migrations)} migration(s) as "
            f"baseline, ran none")
        return 0
    todo = pending(repo, hist, loaded=migrations)
    if not todo:
        say("migrate: nothing pending")
        return 0
    for migration in todo:
        say(f"migrate: {migration.id}_{migration.name}: {len(migration.operations)} operation(s)"
            + (f" ({migration.description})" if migration.description else ""))
        if plan_only:
            for n, (kind, body) in enumerate(migration.operations, start=1):
                say(f"  {n}. {kind} " + " ".join(f"{k}={v}" for k, v in sorted(body.items())))
            continue
        runner = Runner(repo, work, say)
        for n, (kind, body) in enumerate(migration.operations, start=1):
            try:
                say(f"  {n}. {runner.operation(migration, kind, body)}: done")
            except (MigrationError, stacks_mod.StackError, tofu.TofuError) as exc:
                say(f"  {n}. {kind}: FAILED: {exc}")
                say(f"migrate: {migration.id}_{migration.name} stopped at operation {n}; it is not recorded as applied")
                return 1
        hist.setdefault("migrations", []).append({"id": migration.id, "name": migration.name,
                                                  "sha256": migration.sha256, "mode": "applied", "time": journal.now()})
        journal.write_json(HISTORY_KEY, hist)
        say(f"migrate: {migration.id}_{migration.name} applied")
    if plan_only:
        say(f"migrate: {len(todo)} migration(s) pending (nothing run)")
    return 0
