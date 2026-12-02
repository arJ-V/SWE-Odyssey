"""A cross-process limit on how many Harbor trials run at once on this host.

Every atlas trial is five containers plus LocalStack's Lambda containers, and the graders have
live deadlines, so validation runs flake when too many trials share a host (AUTHORING.md: at most
two at a time on a 16-vCPU box). validate_ticket.py and validate_chain.py take a slot around
their `harbor run`, so several of them can be started side by side and still queue.

    ATLAS_HARBOR_SLOTS      how many trials may run at once (default 2; 0 = no limit)
    ATLAS_HARBOR_LOCK_DIR   where the lock files live (default: <tmp>/atlas-harbor-slots)
"""

from __future__ import annotations

import contextlib
import fcntl
import os
import tempfile
import time
from pathlib import Path


@contextlib.contextmanager
def slot(label: str = ""):
    count = int(os.environ.get("ATLAS_HARBOR_SLOTS", "2"))
    if count <= 0:
        yield None
        return
    directory = Path(os.environ.get("ATLAS_HARBOR_LOCK_DIR") or Path(tempfile.gettempdir()) / "atlas-harbor-slots")
    directory.mkdir(parents=True, exist_ok=True)
    handles = [open(directory / f"slot-{i}.lock", "a+") for i in range(count)]
    held = None
    waited = False
    try:
        while held is None:
            for index, handle in enumerate(handles):
                try:
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError:
                    continue
                held = index
                handle.seek(0)
                handle.truncate()
                handle.write(f"{os.getpid()} {label}\n")
                handle.flush()
                break
            else:
                if not waited:
                    print(f"[slots] all {count} Harbor slot(s) busy; waiting", flush=True)
                    waited = True
                time.sleep(5)
        yield held
    finally:
        for handle in handles:
            handle.close()
