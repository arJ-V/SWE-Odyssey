"""Unit tests for the routing generator. Run: python3 -m pytest tests/ (no AWS needed)."""

import json
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from workflow import generator  # noqa: E402


def copy_repo(tmp_path: Path) -> Path:
    for name in ("rules", "workflow", "model"):
        shutil.copytree(REPO / name, tmp_path / name)
    return tmp_path


def test_file_is_up_to_date():
    assert generator.stale(REPO) == []


def test_every_row_becomes_a_rule():
    states = generator.generated_states(REPO)
    assert len(states[generator.CHOICE_STATE]["Choices"]) == len(generator.read_rows(REPO))
    for choice in states[generator.CHOICE_STATE]["Choices"]:
        assert choice["Next"] in states


def test_hand_written_states_survive_a_rebuild(tmp_path):
    repo = copy_repo(tmp_path)
    before = json.loads(generator.machine_path(repo).read_text())
    rows = (repo / "rules" / "routing.csv").read_text().replace("home,0,2500,low,auto_approve,", "home,0,2500,low,review,")
    (repo / "rules" / "routing.csv").write_text(rows)
    assert generator.stale(repo) == [generator.CHOICE_STATE]
    generator.write(repo)
    after = json.loads(generator.machine_path(repo).read_text())
    assert generator.stale(repo) == []
    for name, state in before["States"].items():
        if not generator.is_generated(state):
            assert after["States"][name] == state
