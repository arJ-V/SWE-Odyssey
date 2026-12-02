#!/usr/bin/env python3
"""Rebuild trajectory.json of finished kimi-cli trials with their background subagents.

    ~/.local/share/uv/tools/harbor/bin/python scripts/open_models/rekimi_trajectories.py <jobs dir> [...]

Trials run before harbor_agents.background_subagent_events existed are missing the calls
of subagents kimi-cli started in the background (their events are only in the session's
subagents/<id>/wire.jsonl). For every agent directory under the given paths that holds a
kimi-cli.txt, this converts the logs again with KimiCliPreinstalled's converter and writes
trajectory.json, keeping the first original as trajectory.orig.json. Then rerun
`odyssey account`. Runs with Harbor's Python (it imports harbor).
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))

from harbor_agents import KimiCliPreinstalled  # noqa: E402


def rebuild(agent_dir: Path, model_name: str | None) -> tuple[int, int]:
    """Returns (subagents before, subagents after) for one agent directory."""
    import json
    traj_path = agent_dir / "trajectory.json"
    before = 0
    if traj_path.exists():
        try:
            before = len(json.loads(traj_path.read_text()).get("subagent_trajectories") or [])
            model_name = model_name or (json.loads(traj_path.read_text()).get("agent") or {}).get("model_name")
        except ValueError:
            pass
        orig = agent_dir / "trajectory.orig.json"
        if not orig.exists():
            orig.write_bytes(traj_path.read_bytes())
    agent = object.__new__(KimiCliPreinstalled)
    agent.logs_dir = agent_dir
    agent.model_name = model_name
    agent.logger = logging.getLogger("rekimi")
    agent.version = lambda: "unknown"
    agent.populate_context_post_run(SimpleNamespace())
    after = len(json.loads(traj_path.read_text()).get("subagent_trajectories") or []) if traj_path.exists() else 0
    return before, after


def main(argv: list[str]) -> int:
    total = changed = 0
    for root in argv or ["jobs"]:
        for log in sorted(Path(root).rglob("agent/kimi-cli.txt")):
            before, after = rebuild(log.parent, None)
            total += 1
            changed += after != before
            if after != before:
                print(f"{log.parent}: subagents {before} -> {after}")
    print(f"{total} kimi-cli agent directories, {changed} gained subagents")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
