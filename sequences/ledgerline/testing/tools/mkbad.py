#!/usr/bin/env python3
"""mkbad.py TICKET NAME EDITS.json: a known-bad = the ticket's gold plus edits, as a patch against the start state.
EDITS: [{"file": ..., "old": ..., "new": ...} | {"file": ..., "delete": true} | {"file": ..., "content": ...}]"""
import os
import json, pathlib, subprocess, sys
SEQ = pathlib.Path("/Users/arjunverma/Documents/GitHub/SWE-Odyssey/sequences/ledgerline")
W = pathlib.Path(os.environ.get("LL_WORK", "/tmp/ll-work"))
ticket, name, edits = sys.argv[1], sys.argv[2], json.loads(pathlib.Path(sys.argv[3]).read_text())
tree = W / ticket
git = lambda *a: subprocess.run(["git", *a], cwd=tree, check=True, capture_output=True, text=True).stdout
git("reset", "-q", "--hard"); git("clean", "-qfd")
git("apply", "--whitespace=nowarn", str(SEQ / "tickets" / ticket / "gold.patch"))
for e in edits:
    path = tree / e["file"]
    if e.get("delete"):
        path.unlink()
    elif "content" in e:
        path.parent.mkdir(parents=True, exist_ok=True); path.write_text(e["content"])
    else:
        text = path.read_text()
        assert e["old"] in text, (name, e["file"], e["old"][:70])
        path.write_text(text.replace(e["old"], e["new"], 1))
git("add", "-A")
out = SEQ / "tickets" / ticket / "known_bad" / f"{name}.patch"
out.parent.mkdir(exist_ok=True)
out.write_text(git("diff", "--cached"))
git("reset", "-q", "--hard"); git("clean", "-qfd")
print(f"{ticket} {name}: {len(out.read_text())} bytes")
