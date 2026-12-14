"""For each prober patch: apply it to its start tree, publish every module version it adds or changes
(as `bin/planectl module publish` would at release: the lock entry gets the directory's real hash), and
write the result back as patch.diff (the original kept as patch.orig.diff). Reports what it did."""
import json, shutil, subprocess, sys, tempfile
from pathlib import Path

S = Path(sys.argv[1])        # .../tp_static_leak/terraplane
TREES = Path(sys.argv[2])    # .../tp_static_leak_trees

def git(cwd, *a, inp=None):
    return subprocess.run(["git", *a], cwd=cwd, input=inp, text=True, capture_output=True)

for ticket in sys.argv[3:]:
    for run in sorted((S / ticket).glob("run-*")):
        orig = run / "patch.orig.diff"
        if not orig.exists():
            shutil.copy(run / "patch.diff", orig)
        text = orig.read_text()
        work = Path(tempfile.mkdtemp())
        shutil.copytree(TREES / f"terraplane-{ticket}", work / "t", symlinks=True)
        t = work / "t"
        git(t, "init", "-q"); git(t, "add", "-A"); git(t, "-c", "user.name=x", "-c", "user.email=x@x", "commit", "-qm", "start")
        ok = None
        for args in (["apply"], ["apply", "--recount"], ["apply", "--recount", "-C1"], ["apply", "--recount", "--ignore-whitespace", "-C1"]):
            if git(t, *args, "-", inp=text).returncode == 0:
                ok = " ".join(args); break
        if ok is None:
            done = subprocess.run(["patch", "-p1", "--fuzz=3", "-s"], cwd=t, input=text, text=True, capture_output=True)
            ok = "patch --fuzz=3" if done.returncode == 0 and not list(t.rglob("*.rej")) else None
        if ok is None:
            print(f"{ticket} {run.name}: does not apply; left as is"); continue
        sys.path.insert(0, str(t))
        for m in [k for k in sys.modules if k == "planectl" or k.startswith("planectl.")]:
            del sys.modules[m]
        from planectl import registry
        entries = registry.load(t)
        changed = git(t, "status", "--porcelain", "-uall").stdout.split("\n")
        dirs = sorted({tuple(l[3:].split("/")[1:3]) for l in changed if l[3:].startswith("modules/") and l[3:].count("/") >= 3})
        notes = []
        for name, version in dirs:
            d = t / "modules" / name / version
            if not d.is_dir():
                continue
            digest = registry.tree_hash(d)
            cur = entries.get((name, version))
            if cur and cur.get("sha256") == digest:
                continue
            entries[(name, version)] = {"name": name, "version": version, "sha256": digest,
                                        "status": (cur or {}).get("status", "current")}
            notes.append(f"{name}/{version} ({'re-hashed' if cur else 'added'})")
        if notes:
            registry.save(t, entries)
        sys.path.remove(str(t))
        git(t, "add", "-A")
        diff = git(t, "diff", "--cached", "HEAD").stdout
        (run / "patch.diff").write_text(diff)
        print(f"{ticket} {run.name}: applied with `{ok}`; published: {', '.join(notes) or 'nothing'}")
        shutil.rmtree(work, ignore_errors=True)
