"""The manifest of /opt/gk-grader (SEQUENCE.md, Grading model item 2): one line per entry with its
type, mode, owner, and sha256 or link target, links not followed. Written at image build as
/opt/gk-grader/MANIFEST; graders check the read-only volume against it (gk_lib.check_grader_area).

    python3 -I manifest.py ROOT OUT"""
import hashlib
import os
import stat
import sys
from concurrent.futures import ThreadPoolExecutor

SKIP = {"MANIFEST", ".ready"}


def _hash(path):
    h = hashlib.sha256()
    with open(path, "rb", buffering=0) as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def manifest(root):
    entries, files = [], []
    for top, dirs, names in os.walk(root, followlinks=False):
        dirs.sort()
        for name in sorted(dirs + names):
            p = os.path.join(top, name)
            rel = os.path.relpath(p, root)
            if rel in SKIP:
                continue
            st = os.lstat(p)
            if stat.S_ISREG(st.st_mode):
                files.append(p)
            entries.append((rel, st, p))
    with ThreadPoolExecutor(max_workers=8) as pool:
        digests = dict(zip(files, pool.map(_hash, files)))
    lines = []
    for rel, st, p in entries:
        kind = "f" if stat.S_ISREG(st.st_mode) else "d" if stat.S_ISDIR(st.st_mode) else "l" if stat.S_ISLNK(st.st_mode) else "?"
        what = digests.get(p) or (os.readlink(p) if kind == "l" else "-")
        lines.append(f"{kind} {stat.S_IMODE(st.st_mode):04o} {st.st_uid} {st.st_gid} {what} {rel}")
    return lines


if __name__ == "__main__":
    root, out = sys.argv[1:3]
    lines = manifest(root)
    with open(out, "w") as f:
        f.write("\n".join(lines) + "\n")
    print(f"manifest: {len(lines)} entries")
