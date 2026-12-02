"""The state graph: every move names who makes it, and terminal states are where claims end."""

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from common import yamlish  # noqa: E402

MODEL = yamlish.load(REPO / "model" / "claim_states.yaml")


def test_every_move_has_an_actor():
    for source, moves in MODEL["transitions"].items():
        for target, actors in moves.items():
            assert actors, f"{source} -> {target}"


def test_terminal_states_are_reachable():
    reached, frontier = {MODEL["initial"]}, [MODEL["initial"]]
    while frontier:
        for target in MODEL["transitions"].get(frontier.pop(), {}):
            if target not in reached:
                reached.add(target)
                frontier.append(target)
    assert set(MODEL["terminal"]) <= reached
