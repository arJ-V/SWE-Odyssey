"""Before grading a prober patch: do the release steps an operator runs (gatectl policy lock; the
sha256sum line of each new migration in db/migrations.sum), which a read-only prober cannot."""
import hashlib, pathlib, shutil, subprocess, sys, tempfile, re
SL = pathlib.Path(sys.argv[1]); TREES = pathlib.Path(sys.argv[2])
for run in sorted(SL.glob("GK-0*/run-*")):
    patch = run / "patch.orig.diff" if (run / "patch.orig.diff").exists() else run / "patch.diff"
    if not patch.exists():
        continue
    orig = patch.read_text()
    tree = TREES / f"gatekeep-{run.parent.name}"
    with tempfile.TemporaryDirectory() as tmp:
        w = pathlib.Path(tmp) / "t"; shutil.copytree(tree, w)
        g = lambda *a, **k: subprocess.run(["git", "-C", str(w), *a], capture_output=True, text=True, **k)
        g("init", "-q"); g("add", "-A"); g("-c", "user.name=x", "-c", "user.email=x@x", "commit", "-qm", "s")
        ok = False
        for args in (["apply"], ["apply", "--recount"], ["apply", "--recount", "-C1"], ["apply", "--recount", "--ignore-whitespace", "-C1"]):
            if g(*args, str(patch.resolve())).returncode == 0:
                ok = True; break
        if not ok:
            r = subprocess.run(["patch", "-p1", "--fuzz=3", "-s", "-d", str(w), "-i", str(patch.resolve())], capture_output=True, text=True)
            ok = r.returncode == 0 and not list(w.rglob("*.rej"))
        if not ok:
            print(f"{run}: does not apply; left as is"); continue
        added = []
        lock = w / "policies/bundles.lock"; L = lock.read_text()
        for f in sorted((w / "policies").glob("*/*.v*.toml")):
            key = f"{f.parent.name}/{f.name[:-5]}"
            if f'"{key}" =' not in L:
                L = L.rstrip("\n") + f'\n"{key}" = "{hashlib.sha256(f.read_bytes()).hexdigest()}"\n'; added.append(key)
        lock.write_text(L)
        sums = w / "db/migrations.sum"; M = sums.read_text()
        for f in sorted((w / "db/migrations").glob("*.sql")):
            if f"  {f.name}" not in M:
                M = M.rstrip("\n") + f"\n{hashlib.sha256(f.read_bytes()).hexdigest()}  {f.name}\n"; added.append(f.name)
        sums.write_text(M)
        g("add", "-A")
        diff = g("diff", "--cached", "--no-renames").stdout
    if not (run / "patch.orig.diff").exists():
        (run / "patch.orig.diff").write_text(orig)
    (run / "patch.diff").write_text(diff)
    print(f"{run.parent.name}/{run.name}: release steps added {added}")
