"""scripts/analysis/paired_speedup.py: pairing, placebo and setup tickets."""

import importlib.util
import math
from pathlib import Path

_PATH = Path(__file__).resolve().parents[1] / "scripts" / "analysis" / "paired_speedup.py"
_spec = importlib.util.spec_from_file_location("paired_speedup", _PATH)
ps = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ps)


def _row(job, ticket, position, work, reward=1, role="core", sequence="s1"):
    return {"job": job, "sequence": sequence, "ticket": ticket, "position": str(position), "role": role,
            "reward": str(reward), "it_delta_net": str(work), "exception": "", "arm": "paired"}


def test_speedup_is_geomean_of_fresh_over_experienced_from_position_2():
    exp = [_row("m-s1-exp", "T1", 1, 100), _row("m-s1-exp", "T2", 2, 50), _row("m-s1-exp", "T3", 3, 100)]
    fresh = [_row("m-s1-fresh-t1", "T1", 1, 100), _row("m-s1-fresh-t2", "T2", 1, 100),
             _row("m-s1-fresh-t3", "T3", 1, 100)]
    summary = ps.summarize(exp, fresh, "it_delta_net")
    assert summary["pairs"] == 2
    assert math.isclose(summary["speedup"], math.sqrt(2.0))
    assert math.isclose(summary["placebo"], 1.0)


def test_setup_ticket_is_neither_paired_nor_counted_in_solve_rates():
    exp = [_row("m-s1-exp", "T1", 1, 100), _row("m-s1-exp", "T2", 2, 10, role="setup"),
           _row("m-s1-exp", "T3", 3, 50)]
    fresh = [_row("m-s1-fresh-t1", "T1", 1, 100), _row("m-s1-fresh-t2", "T2", 1, 100, reward=0, role="setup"),
             _row("m-s1-fresh-t3", "T3", 1, 100)]
    summary = ps.summarize(exp, fresh, "it_delta_net")
    assert summary["pairs"] == 1
    assert math.isclose(summary["speedup"], 2.0)
    assert summary["solved_experienced"] == [2, 2]
    assert summary["solved_fresh"] == [2, 2]
    assert summary["setup_tickets"] == ["s1/T2"]
    assert "setup tickets, not scored: 1" in ps.line(summary)
