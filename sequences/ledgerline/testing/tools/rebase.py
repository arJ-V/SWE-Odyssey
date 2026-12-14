#!/usr/bin/env python3
"""rebase.py [FROM]: regenerate every gold patch and known-bad on the current base (fuzzy apply, then a clean diff).
Stops at the first patch that does not apply."""
import os
import pathlib, re, subprocess, sys
SEQ = pathlib.Path("/Users/arjunverma/Documents/GitHub/SWE-Odyssey/sequences/ledgerline")
W = pathlib.Path(os.environ.get("LL_WORK", "/tmp/ll-work"))
MK = str(pathlib.Path(__file__).resolve().parent / "mkstate.sh")
order = ["LL-01", "LL-02", "LL-03", "LL-04", "LL-05", "LL-06", "LL-07", "LL-08"]
start = order.index(sys.argv[1]) if len(sys.argv) > 1 else 0

# Base files changed since the patches were made, as they were then (for hunks that no longer apply).
OLD_IMAGES = {}
_old = pathlib.Path(__file__).with_name("old_images")
for path in _old.rglob("*") if _old.is_dir() else []:
    if path.is_file():
        OLD_IMAGES[path.relative_to(_old).as_posix()] = path.read_text()


def post_image(patch_text, name):
    """The new content of `name` when its hunk in the patch replaces the whole file (starts at line 1)."""
    for block in re.split(r"(?m)^diff --git ", patch_text):
        if block.startswith(f"a/{name} "):
            hunks = block.split("\n@@")[1:]
            if len(hunks) != 1 or not re.match(r" -1(,\d+)? \+1(,\d+)? @@", hunks[0]):
                return None
            lines = [l[1:] for l in hunks[0].splitlines()[1:] if l[:1] in ("+", " ")]
            return "\n".join(lines) + "\n"
    return None


def regen(tree, patch, out):
    run = lambda *a, **k: subprocess.run(a, cwd=tree, capture_output=True, text=True, **k)
    run("git", "reset", "-q", "--hard"); run("git", "clean", "-qfd")
    r = run("git", "apply", "--whitespace=nowarn", str(patch))
    if r.returncode != 0:
        r = run("patch", "-p1", "-E", "--fuzz=3", "--no-backup-if-mismatch", "-i", str(patch))
        rejected = re.findall(r"saving rejects to '?([^'\n]+)\.rej", r.stdout) + re.findall(r"hunks? FAILED -- saving rejects to file (\S+)\.rej", r.stdout)
        failed_files = re.findall(r"hunks? failed--saving rejects to '([^']+)\.rej'", r.stdout)
        for name in failed_files:
            (pathlib.Path(tree) / f"{name}.rej").unlink(missing_ok=True)
        for name in set(failed_files):
            image = post_image(pathlib.Path(patch).read_text(), name)
            if image is None and name in OLD_IMAGES:
                (pathlib.Path(tree) / name).write_text(OLD_IMAGES[name])
                r2 = run("git", "apply", "--whitespace=nowarn", f"--include={name}", str(patch))
                if r2.returncode != 0:
                    sys.exit(f"{patch}: {name} does not apply on its old image either: {r2.stderr[-400:]}")
                continue
            if image is None:
                sys.exit(f"{patch}: {name} does not apply and is not a whole-file hunk")
            (pathlib.Path(tree) / name).write_text(image)
        if r.returncode != 0 and not failed_files:
            sys.exit(f"{patch} does not apply:\n{r.stdout[-1500:]}{r.stderr[-500:]}")
    for name in run("git", "diff", "--name-only").stdout.split():
        path = pathlib.Path(tree) / name
        if path.is_file() and path.stat().st_size == 0:
            path.unlink()          # a file the patch emptied is a file it deletes
    run("git", "add", "-A")
    out.write_text(run("git", "diff", "--cached").stdout)
    run("git", "reset", "-q", "--hard"); run("git", "clean", "-qfd")

for t in order[start:]:
    subprocess.run([MK, t], check=True, capture_output=True)
    tree = W / t
    for bad in sorted((SEQ / "tickets" / t / "known_bad").glob("*.patch")):
        regen(tree, bad, bad)
    regen(tree, SEQ / "tickets" / t / "gold.patch", SEQ / "tickets" / t / "gold.patch")
    print(t, "rebased")
