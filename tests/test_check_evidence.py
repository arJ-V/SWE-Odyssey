"""scripts/qa/check_evidence.py: quoted evidence must exist at the cited line."""

import importlib.util
from pathlib import Path

_PATH = Path(__file__).resolve().parents[1] / "scripts" / "qa" / "check_evidence.py"
_spec = importlib.util.spec_from_file_location("check_evidence", _PATH)
ce = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ce)


def _setup(tmp_path):
    (tmp_path / "t").mkdir()
    (tmp_path / "t" / "ticket.md").write_text("line one\nAmounts are stored as\ninteger minor units.\nlast line\n")
    report = tmp_path / "review.md"
    report.write_text(
        "| criterion | severity | evidence | why |\n|---|---|---|---|\n"
        '| D3 | 2 | `t/ticket.md:2` "amounts are stored as integer minor units" | states the fact |\n'
        '| A1 | 1 | `t/ticket.md:1` "something never written" | invented |\n'
        '| B3 | 2 | `t/missing.md:4` "x" | wrong file |\n'
        '| E1 | 1 | `t/ticket.md:9` | out of range |\n'
    )
    return report


def test_matches_wrapped_quote_and_flags_invented_ones(tmp_path):
    results = ce.check_report(_setup(tmp_path), [tmp_path])
    status = {crit: ok for crit, ok, _ in results}
    assert status == {"D3": True, "A1": False, "B3": False, "E1": False}


def test_exit_status_is_one_when_any_citation_fails(tmp_path):
    assert ce.main([str(_setup(tmp_path)), "--root", str(tmp_path)]) == 1


def test_ellipsis_abridged_quote(tmp_path):
    (tmp_path / "a.md").write_text("The poster writes entries and nothing else may write them.\n")
    report = tmp_path / "r.md"
    report.write_text('| crit | sev | evidence | why |\n|---|---|---|---|\n| S2 | 1 | `a.md:1` "The poster writes ... may write them" | ok |\n')
    assert ce.main([str(report), "--root", str(tmp_path)]) == 0
