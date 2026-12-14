#!/usr/bin/env python3
"""normalize.py TICKET RUN_DIR: what a release would do to a read-only patch before it ships:
real SHA-256 digests in contracts/events/catalog.yaml for every schema file, and the patch's new
deploy/ops steps renumbered to the next free numbers. Writes patch.diff (original kept as patch.orig.diff)."""
import os
import hashlib, pathlib, re, subprocess, sys
B = pathlib.Path(__file__).resolve().parent
ticket, run = sys.argv[1], pathlib.Path(sys.argv[2])
subprocess.run([str(B / "mkstate.sh"), ticket], check=True, capture_output=True)
tree = pathlib.Path(os.environ.get("LL_WORK", "/tmp/ll-work")) / ticket
sh = lambda *a, **k: subprocess.run(a, cwd=tree, capture_output=True, text=True, **k)
orig = run / "patch.orig.diff"
if not orig.exists():
    orig.write_text((run / "patch.diff").read_text())
notes = []
for attempt in (["git", "apply", "--whitespace=nowarn"], ["git", "apply", "--whitespace=nowarn", "--recount"],
                ["git", "apply", "--whitespace=nowarn", "--recount", "-C1"], ["git", "apply", "--whitespace=nowarn", "--recount", "--ignore-whitespace", "-C1"]):
    r = sh(*attempt, str(orig))
    if r.returncode == 0:
        notes.append("applied: " + " ".join(attempt[2:]) or "plain"); break
else:
    r = sh("patch", "-p1", "-E", "--fuzz=3", "--no-backup-if-mismatch", "-i", str(orig))
    if r.returncode != 0:
        print(f"{ticket} {run.name}: does not apply; left as is"); sys.exit(0)
    notes.append("applied: patch --fuzz=3")
# catalog digests
catalog = tree / "contracts/events/catalog.yaml"
text = catalog.read_text()
def fix(m):
    detail, version = m.group("detail"), m.group("v")
    path = tree / "contracts/events" / detail / f"v{version}.json"
    if path.is_file():
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != m.group("sha"):
            notes.append(f"digest {detail} v{version}")
        return m.group(0).replace(m.group("sha"), digest)
    return m.group(0)
out, current = [], None
for line in text.splitlines(keepends=True):
    head = re.match(r"^  ([A-Za-z0-9]+):\s*$", line)
    if head:
        current = head.group(1)
    m = re.match(r'^(?P<pre>\s+(?P<v>\d+):\s*\{sha256:\s*")(?P<sha>[^"]*)(?P<post>".*)$', line)
    if m and current:
        path = tree / "contracts/events" / current / f"v{m.group('v')}.json"
        if path.is_file():
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            if digest != m.group("sha"):
                notes.append(f"digest {current} v{m.group('v')}")
            line = m.group("pre") + digest + m.group("post") + ("\n" if line.endswith("\n") else "")
    out.append(line)
catalog.write_text("".join(out))
# release steps: renumber the new ones after the highest the start state has applied
start_steps = {p.name for p in (tree / "deploy/ops").glob("*.py")} if (tree / "deploy/ops").is_dir() else set()
committed = sh("git", "ls-files", "deploy/ops").stdout.split()
highest = max([17] + [int(pathlib.Path(p).name[:4]) for p in committed if re.match(r"\d{4}_", pathlib.Path(p).name)])
new = sorted(p for p in (tree / "deploy/ops").glob("*.py") if re.match(r"\d{4}_", p.name) and f"deploy/ops/{p.name}" not in committed)
for p in new:
    highest += 1
    target = p.with_name(f"{highest:04d}_{p.name[5:]}")
    if target != p:
        p.rename(target); notes.append(f"renumbered {p.name} -> {target.name}")
sh("git", "add", "-A")
(run / "patch.diff").write_text(sh("git", "diff", "--cached").stdout)
(run / "normalize.txt").write_text("\n".join(notes) + "\n")
sh("git", "reset", "-q", "--hard"); sh("git", "clean", "-qfd")
print(f"{ticket} {run.name}: {'; '.join(notes)}")
