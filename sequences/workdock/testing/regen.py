#!/usr/bin/env python3
"""Carry workdock's reference and known-bad patches from one base to another (a base rewrite).

    python3 regen.py init  OLD_SEQ WORK          # OLD_SEQ: a copy of sequences/workdock before the rewrite
    python3 regen.py gold  WORK WD-0N            # cherry-pick the old gold onto the new start state
    python3 regen.py save  WORK WD-0N            # after resolving: write tickets/WD-0N/gold.patch
    python3 regen.py kb    WORK WD-0N [NAME...]  # carry the known-bads onto the new gold; write the clean ones
    python3 regen.py kbsave WORK WD-0N NAME      # after resolving one known-bad's conflicts: write it
    python3 regen.py registries WORK              # rewrite every gold's and known-bad's registry.gen.ts
                                                  # hunks for the current base (after a base change that
                                                  # adds or changes an extension); WORK is scratch

How: one git repository (WORK/git) holds both chains. Old chain: the old base, each old gold
committed on the old start state (branch old/WD-0N), and each old known-bad as a commit whose
parent is the old gold and whose tree is the known-bad's (old-kb/WD-0N/NAME): its change relative to
the reference. New chain: the new base (this sequence's environment/repo), and each new gold
(branch new/WD-0N, on new/<previous>). A gold carries over by cherry-picking old/WD-0N; a known-bad by
cherry-picking old-kb/... onto new/WD-0N, so it stays "the reference plus the defect". Conflicts are
left in WORK/git's working tree for a person to resolve (then `git add -A && git cherry-pick
--continue`, then `save`). Migration files of the old patches are renumbered first (MIGRATIONS).
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parent
SEQ = HERE.parent
TICKETS = [f"WD-0{n}" for n in range(1, 9)]
# Old migration number -> new (the base gained 0009-0011).
MIGRATIONS = {"0009_": "0012_", "0010_": "0013_", "0011_": "0014_"}
ENV = {**os.environ, "GIT_AUTHOR_NAME": "regen", "GIT_AUTHOR_EMAIL": "regen@localhost", "GIT_COMMITTER_NAME": "regen",
       "GIT_COMMITTER_EMAIL": "regen@localhost", "GIT_AUTHOR_DATE": "2024-01-01T00:00:00+0000",
       "GIT_COMMITTER_DATE": "2024-01-01T00:00:00+0000"}


def git(work: Path, *args: str, check: bool = True, input: str | None = None) -> subprocess.CompletedProcess:
    done = subprocess.run(["git", "-C", str(work / "git"), *args], capture_output=True, text=True, env=ENV, input=input)
    if check and done.returncode:
        raise SystemExit(f"git {' '.join(args)}: {done.stderr.strip() or done.stdout.strip()}")
    return done


def renumber(text: str) -> str:
    for old, new in MIGRATIONS.items():
        text = re.sub(rf"(db/migrations/){old}", rf"\g<1>{new}", text)
    return text


def load_tree(work: Path, source: Path) -> None:
    repo = work / "git"
    for entry in repo.iterdir():
        if entry.name != ".git":
            shutil.rmtree(entry) if entry.is_dir() and not entry.is_symlink() else entry.unlink()
    shutil.copytree(source, repo, dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns(".git", "node_modules", "dist", "*.tsbuildinfo"))


def apply(work: Path, patch: str, what: str) -> None:
    done = git(work, "apply", "--whitespace=nowarn", "-", check=False, input=patch)
    if done.returncode:
        raise SystemExit(f"{what} does not apply to the old start state: {done.stderr.strip()}")


def init(old_seq: Path, work: Path) -> None:
    if work.exists():
        shutil.rmtree(work)
    (work / "git").mkdir(parents=True)
    git(work, "init", "-q", "-b", "old/base")
    load_tree(work, old_seq / "environment/repo")
    git(work, "add", "-A")
    git(work, "commit", "-q", "-m", "old base")
    for ticket in TICKETS:
        tdir = old_seq / "tickets" / ticket
        start = git(work, "rev-parse", "HEAD").stdout.strip()
        apply(work, renumber((tdir / "gold.patch").read_text()), f"{ticket} gold")
        git(work, "add", "-A")
        git(work, "commit", "-q", "-m", f"{ticket} gold (old)")
        gold = git(work, "rev-parse", "HEAD").stdout.strip()
        git(work, "branch", "-f", f"old/{ticket}", gold)
        config = tomllib.loads((tdir / "ticket.toml").read_text())
        for kb in config.get("known_bad", []):
            git(work, "checkout", "-q", start)
            apply(work, renumber((tdir / kb["patch"]).read_text()), f"{ticket} known-bad {kb['name']}")
            git(work, "add", "-A")
            tree = git(work, "write-tree").stdout.strip()
            commit = git(work, "commit-tree", tree, "-p", gold, "-m", f"{ticket} known-bad {kb['name']} (old)").stdout.strip()
            git(work, "branch", "-f", f"old-kb/{ticket}/{kb['name']}", commit)
            git(work, "checkout", "-q", "-f", gold)
        git(work, "checkout", "-q", gold)
    git(work, "checkout", "-q", "--orphan", "new/base")
    load_tree(work, SEQ / "environment/repo")
    git(work, "add", "-A")
    git(work, "commit", "-q", "-m", "new base")
    print(f"regen: {work}/git ready; next: regen.py gold {work} WD-01")


def previous(ticket: str) -> str:
    i = TICKETS.index(ticket)
    return "new/base" if i == 0 else f"new/{TICKETS[i - 1]}"


def rebuild(work: Path) -> None:
    """The new chain again from the saved gold patches (after a patch was edited by hand)."""
    git(work, "checkout", "-q", "-f", "new/base")
    for ticket in TICKETS:
        git(work, "checkout", "-q", "-f", "-B", f"new/{ticket}", previous(ticket))
        patch = (SEQ / "tickets" / ticket / "gold.patch").read_text()
        done = git(work, "apply", "--index", "--whitespace=nowarn", "-", check=False, input=patch)
        if done.returncode:
            raise SystemExit(f"{ticket}: gold.patch does not apply: {done.stderr.strip()}")
        git(work, "commit", "-q", "--no-verify", "-m", f"{ticket} gold (new)")
    print("regen: new chain rebuilt from the gold patches")


REGISTRIES = ("packages/api/src/extensions/registry.gen.ts", "packages/client/src/extensions/registry.gen.ts")


def strip_registries(patch: str) -> str:
    """The patch without its hunks for the generated registries (they are regenerated)."""
    parts = re.split(r"(?m)^(?=diff --git )", patch)
    return "".join(p for p in parts if not any(f" a/{r} " in p.split("\n", 1)[0] for r in REGISTRIES))


def registries(work: Path) -> int:
    """Every gold and known-bad on the current base: applied without its registry hunks, `dockctl gen`
    run, and written back as the diff from its start state. Stops at a patch that no longer applies
    for any other reason (that one needs a person: `gold`/`kb` above)."""
    if work.exists():
        shutil.rmtree(work)
    (work / "git").mkdir(parents=True)
    git(work, "init", "-q", "-b", "registries")
    load_tree(work, SEQ / "environment/repo")
    git(work, "add", "-A")
    git(work, "commit", "-q", "-m", "base")
    failures = 0
    for ticket in TICKETS:
        start = git(work, "rev-parse", "HEAD").stdout.strip()
        tdir = SEQ / "tickets" / ticket
        config = tomllib.loads((tdir / "ticket.toml").read_text())
        entries = [("gold", tdir / "gold.patch")] + [(kb["name"], tdir / kb["patch"]) for kb in config.get("known_bad", [])]
        gold_commit = None
        for name, path in entries:
            git(work, "checkout", "-q", "-f", start)
            git(work, "clean", "-qfd")
            done = git(work, "apply", "--whitespace=nowarn", "-", check=False, input=strip_registries(path.read_text()))
            if done.returncode:
                print(f"regen: {ticket} {name}: does not apply (not the registries): {done.stderr.strip()[:300]}")
                failures += 1
                continue
            subprocess.run(["node", "tools/dockctl/main.mjs", "gen"], cwd=work / "git", capture_output=True, check=True)
            git(work, "add", "-A")
            new = git(work, "diff", "--cached", "--binary", start).stdout
            if new != path.read_text():
                path.write_text(new)
                print(f"regen: {ticket} {name}: rewritten")
            if name == "gold":
                git(work, "commit", "-q", "--no-verify", "-m", f"{ticket} gold")
                gold_commit = git(work, "rev-parse", "HEAD").stdout.strip()
            else:
                git(work, "reset", "-q", "--hard")
        if gold_commit is None:
            print(f"regen: {ticket}: the gold does not apply; stopping")
            return 1
        git(work, "checkout", "-q", "-f", gold_commit)
    print(f"regen: registries done, {failures} patch(es) that need a person")
    return 1 if failures else 0


def gold(work: Path, ticket: str) -> None:
    git(work, "checkout", "-q", "-f", "-B", f"new/{ticket}", previous(ticket))
    done = git(work, "cherry-pick", "--no-commit", f"old/{ticket}", check=False)
    status = git(work, "status", "--porcelain").stdout
    conflicts = [l[3:] for l in status.splitlines() if l[:2] in ("UU", "AA", "DU", "UD", "AU", "UA", "DD")]
    if done.returncode or conflicts:
        print(f"regen: {ticket}: conflicts in {conflicts or '(see git status)'}; resolve in {work}/git, then `regen.py save`")
        return
    print(f"regen: {ticket}: applied cleanly; check it, then `regen.py save {work} {ticket}`")


def save(work: Path, ticket: str) -> None:
    git(work, "add", "-A")
    if git(work, "diff", "--cached", "--quiet", check=False).returncode:
        git(work, "commit", "-q", "--no-verify", "-m", f"{ticket} gold (new)")
    git(work, "cherry-pick", "--quit", check=False)
    if git(work, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip() != f"new/{ticket}":
        git(work, "branch", "-f", f"new/{ticket}", "HEAD")
    patch = git(work, "diff", "--binary", previous(ticket), f"new/{ticket}").stdout
    (SEQ / "tickets" / ticket / "gold.patch").write_text(patch)
    print(f"regen: wrote tickets/{ticket}/gold.patch ({len(patch)} bytes)")


def kb(work: Path, ticket: str, names: list[str]) -> None:
    tdir = SEQ / "tickets" / ticket
    config = tomllib.loads((tdir / "ticket.toml").read_text())
    for entry in config.get("known_bad", []):
        name = entry["name"]
        if names and name not in names:
            continue
        ref = f"old-kb/{ticket}/{name}"
        if git(work, "rev-parse", "--verify", "-q", ref, check=False).returncode:
            print(f"regen: {ticket} {name}: no old known-bad (new one: write it by hand)")
            continue
        git(work, "checkout", "-q", "-f", f"new/{ticket}")
        done = git(work, "cherry-pick", "--no-commit", ref, check=False)
        status = git(work, "status", "--porcelain").stdout
        conflicts = [l[3:] for l in status.splitlines() if l[:2] in ("UU", "AA", "DU", "UD", "AU", "UA", "DD")]
        # Documentation is never what a known-bad is about: take the new reference's. A manifest is
        # the known-bad's own (then given its activity declarations); the registries are generated.
        for path in list(conflicts):
            side = "--ours" if path.endswith(".md") or path.endswith("registry.gen.ts") else \
                "--theirs" if path.endswith("manifest.json") else None
            if side:
                git(work, "checkout", side, "--", path)
                git(work, "add", "--", path)
                conflicts.remove(path)
        normalise(work)
        if conflicts:
            if len(names) == 1:
                print(f"regen: {ticket} {name}: CONFLICT {conflicts}: resolve in the tree, then `regen.py kbsave`")
                return
            print(f"regen: {ticket} {name}: CONFLICT {conflicts}")
            git(work, "cherry-pick", "--abort", check=False)
            git(work, "reset", "-q", "--hard")
            continue
        kbsave(work, ticket, name)
    git(work, "checkout", "-q", "-f", f"new/{ticket}")


# Server commands without an "activity" declaration get one (H5-activity): "none" for these.
ACTIVITY_NONE = {"macros.save", "core.project.pin", "core.project.unpin", "bulk-archive.archive"}


def normalise(work: Path) -> None:
    """Every server command declares activity; the registries are regenerated (node, dockctl gen)."""
    import collections
    import json
    root = work / "git"
    for path in sorted(root.glob("extensions/*/manifest.json")):
        try:
            manifest = json.loads(path.read_text(), object_pairs_hook=collections.OrderedDict)
        except ValueError:
            continue
        changed = False
        for command in manifest.get("commands", []):
            if not isinstance(command, dict) or command.get("runs") == "client" or "activity" in command:
                continue
            value = "none" if command.get("id") in ACTIVITY_NONE else "record"
            items = list(command.items())
            at = next((i + 1 for i, (k, _) in enumerate(items) if k == "invalidates"), len(items))
            items.insert(at, ("activity", value))
            command.clear()
            command.update(items)
            changed = True
        if changed:
            text = json.dumps(manifest, indent=2, ensure_ascii=False)
            text = re.sub(r'\[\s+("[^"\]]*"(?:,\s+"[^"\]]*")*)\s+\]',
                          lambda m: "[" + re.sub(r",\s+", ", ", m.group(1)) + "]", text)
            path.write_text(re.sub(r"\[\s+\]", "[]", text) + "\n")
    subprocess.run(["node", "tools/dockctl/main.mjs", "gen"], cwd=root, capture_output=True, check=True)


def kbsave(work: Path, ticket: str, name: str) -> None:
    tdir = SEQ / "tickets" / ticket
    config = tomllib.loads((tdir / "ticket.toml").read_text())
    entry = next(e for e in config["known_bad"] if e["name"] == name)
    git(work, "add", "-A")
    patch = git(work, "diff", "--cached", "--binary", previous(ticket)).stdout
    (tdir / entry["patch"]).write_text(patch)
    git(work, "reset", "-q", "--hard")
    git(work, "cherry-pick", "--quit", check=False)
    git(work, "checkout", "-q", "-f", f"new/{ticket}")
    print(f"regen: {ticket} {name}: ok")


def main(argv: list[str]) -> int:
    if len(argv) < 3:
        print(__doc__)
        return 2
    command = argv[1]
    if command == "init":
        init(Path(argv[2]).resolve(), Path(argv[3]).resolve())
    elif command == "gold":
        gold(Path(argv[2]).resolve(), argv[3])
    elif command == "save":
        save(Path(argv[2]).resolve(), argv[3])
    elif command == "kb":
        kb(Path(argv[2]).resolve(), argv[3], argv[4:])
    elif command == "registries":
        return registries(Path(argv[2]).resolve())
    elif command == "rebuild":
        rebuild(Path(argv[2]).resolve())
    elif command == "normalise":
        normalise(Path(argv[2]).resolve())
    elif command == "kbsave":
        kbsave(Path(argv[2]).resolve(), argv[3], argv[4])
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
