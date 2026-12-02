"""Seed data: the archive of published articles and the newsletter sign-ups (seed/), loaded once."""

import importlib.util
import sys

import support

ORDER = 90


def deploy() -> None:
    tools = str(support.REPO / "tools")
    if tools not in sys.path:
        sys.path.insert(0, tools)
    spec = importlib.util.spec_from_file_location("newsdesk_seed_tool", support.REPO / "tools" / "seed.py")
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    tool.seed(log=support.log)
