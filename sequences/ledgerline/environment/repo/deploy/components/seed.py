"""Seed: loads the sample merchants' history through the posting queue and builds their statements."""

import importlib.util

from support import REPO, log

ORDER = 90


def deploy() -> None:
    # The work is the operator script tools/seed.py; the component runs it on every deploy.
    spec = importlib.util.spec_from_file_location("seed_tool", REPO / "tools" / "seed.py")
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    log(f"seed ready: {tool.load(REPO, log=log)}")
