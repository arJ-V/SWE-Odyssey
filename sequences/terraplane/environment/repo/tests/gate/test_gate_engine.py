"""gate/engine.py: findings, their order, loading rules, a rule that breaks, and the exit code."""

from __future__ import annotations

import json

import pytest

from gate import engine
from gate_testkit import ROOT, write

F = engine.Finding


def test_finding_lines():
    assert F("H1-registry", "stacks/dev/x/main.tf:4", "bad", block='module "a"').line() == \
        'FAIL H1-registry stacks/dev/x/main.tf:4 module "a": bad'
    assert F("H3-no-destroy", "waivers/prod/x.yaml", "standing", level="NOTE").line() == \
        "NOTE H3-no-destroy waivers/prod/x.yaml: standing"


def test_findings_sort_by_rule_path_then_line_as_a_number():
    found = [F("H4", "stacks/a/main.tf:10", "x"), F("H1", "z", "x"), F("H4", "stacks/a/main.tf:9", "x"),
             F("H4", "stacks/a/main.tf", "x")]
    ordered = [f.where for f in sorted(found, key=engine.sort_key)]
    assert ordered == ["z", "stacks/a/main.tf", "stacks/a/main.tf:9", "stacks/a/main.tf:10"]


def test_the_repository_rules_load():
    rules = engine.load_rules(ROOT / "gate" / "rules")
    assert {r.RULE for r in rules} >= {"H1-registry", "H2-catalog", "H2-policy", "H3-no-destroy",
                                       "H4-state-layout", "H5-migrations"}
    assert all(callable(r.check) for r in rules)


def test_a_rule_without_rule_or_check_is_refused(tmp_path):
    write(tmp_path / "rules" / "broken.py", "def check(repo):\n    return []\n")
    with pytest.raises(SystemExit, match="must define RULE and check"):
        engine.load_rules(tmp_path / "rules")


def test_files_starting_with_underscore_are_helpers(tmp_path):
    write(tmp_path / "rules" / "_shared.py", "X = 1\n")
    write(tmp_path / "rules" / "one.py", "RULE = 'T-1'\ndef check(repo):\n    return []\n")
    assert [r.RULE for r in engine.load_rules(tmp_path / "rules")] == ["T-1"]


def fake_repo(tmp_path, *rules: str):
    for n, body in enumerate(rules):
        write(tmp_path / "gate" / "rules" / f"r{n}.py", body)
    return tmp_path


OK = "from gate.engine import Finding\nRULE = 'T-OK'\ndef check(repo):\n    return [Finding(RULE, 'a', 'fine', level='NOTE')]\n"
FAILS = "from gate.engine import Finding\nRULE = 'T-FAIL'\ndef check(repo):\n    return [Finding(RULE, 'b:2', 'wrong')]\n"
RAISES = "RULE = 'T-RAISE'\ndef check(repo):\n    raise KeyError('services')\n"


def test_a_rule_that_raises_fails_the_gate_with_its_name(tmp_path):
    found, count = engine.collect(fake_repo(tmp_path, OK, RAISES))
    assert count == 2
    assert [f.line() for f in found if f.level == "FAIL"] == \
        ["FAIL T-RAISE gate/rules/r1.py: rule failed to run: KeyError: 'services'"]


def test_only_runs_the_rules_asked_for(tmp_path):
    found, count = engine.collect(fake_repo(tmp_path, OK, FAILS), only=["T-OK"])
    assert count == 1 and [f.rule for f in found] == ["T-OK"]


def test_run_prints_findings_and_a_summary(tmp_path, capsys):
    assert engine.run(fake_repo(tmp_path, OK, FAILS)) == 1
    out = capsys.readouterr()
    assert out.out.splitlines() == ["FAIL T-FAIL b:2: wrong", "NOTE T-OK a: fine"]
    assert out.err.strip() == "gate: 2 static rule(s); 1 finding(s), 0 warning(s)"


def test_run_passes_with_notes_only(tmp_path, capsys):
    assert engine.run(fake_repo(tmp_path, OK)) == 0


def test_run_as_json(tmp_path, capsys):
    assert engine.run(fake_repo(tmp_path, OK, FAILS), as_json=True) == 1
    doc = json.loads(capsys.readouterr().out)
    assert doc["rules"] == 2
    assert doc["findings"][0] == {"rule": "T-FAIL", "where": "b:2", "what": "wrong", "block": "", "level": "FAIL"}


def test_short_and_stack_rel(tmp_path):
    assert engine.short("a   b\n c") == "a b c"
    assert engine.short("x" * 200, 20) == "x" * 17 + "..."
    assert engine.stack_rel(tmp_path / "stacks" / "dev" / "x", tmp_path) == "stacks/dev/x"
