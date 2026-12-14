#!/usr/bin/env python3
"""rebad.py TICKET OLD_GOLD [NAME...]: carry known-bads over to a changed gold. Each known-bad was the old gold plus
its own edits; those edits (old gold -> known-bad) are applied three-way on the new gold (tickets/T/gold.patch).
Needs $LL_WORK/T from mkstate.sh. Prints what did not carry over."""
import os, pathlib, subprocess, sys
SEQ = pathlib.Path(__file__).resolve().parents[2]
W = pathlib.Path(os.environ.get("LL_WORK", "/tmp/ll-work"))
ticket, old_gold = sys.argv[1], pathlib.Path(sys.argv[2]).resolve()
tree = W / ticket
def git(*a, check=True, inp=None):
    r = subprocess.run(["git", *a], cwd=tree, capture_output=True, text=True, input=inp)
    if check and r.returncode:
        raise SystemExit(f"git {' '.join(a)}: {r.stderr[-800:]}")
    return r
start = git("rev-list", "--max-parents=0", "HEAD").stdout.strip() and git("rev-parse", "HEAD").stdout.strip()
def commit_with(patch, msg):
    git("reset", "-q", "--hard"); git("clean", "-qfd"); git("checkout", "-q", "--detach", start)
    git("apply", "--whitespace=nowarn", str(patch)); git("add", "-A")
    git("-c", "user.name=w", "-c", "user.email=w@x", "commit", "-qm", msg, "--allow-empty")
    return git("rev-parse", "HEAD").stdout.strip()
old = commit_with(old_gold, "old gold")
new = commit_with(SEQ / "tickets" / ticket / "gold.patch", "new gold")
names = sys.argv[3:] or [p.stem for p in sorted((SEQ / "tickets" / ticket / "known_bad").glob("*.patch"))]
for name in names:
    path = SEQ / "tickets" / ticket / "known_bad" / f"{name}.patch"
    bad = commit_with(path, name)
    edits = git("diff", "--binary", old, bad).stdout
    git("reset", "-q", "--hard"); git("clean", "-qfd"); git("checkout", "-q", "--detach", new)
    r = git("apply", "-3", "--whitespace=nowarn", check=False, inp=edits) if edits else None
    if r is not None and r.returncode:
        print(f"{ticket} {name}: edits do not apply on the new gold:\n{r.stderr[-800:]}"); continue
    if git("diff", "--name-only", "--diff-filter=U").stdout.strip():
        print(f"{ticket} {name}: conflicts"); continue
    git("add", "-A")
    path.write_text(git("diff", "--cached", start).stdout)
    print(f"{ticket} {name}: carried over")
git("reset", "-q", "--hard"); git("clean", "-qfd"); git("checkout", "-q", "--detach", start)
