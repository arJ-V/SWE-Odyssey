"""Offline tests of the atlas-commerce generator (no Docker).

    uv run --python 3.12 python -m pytest -q scripts/atlas/test_compile_atlas.py
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT))

import compile_atlas as ca  # noqa: E402
from odyssey import accounting, design, spec  # noqa: E402

SEQ = ROOT / "archive" / "pilot" / "atlas-commerce"
EXTRA = SEQ / "testing" / "tickets"
PLACEHOLDER_MARK = "REFONLY-c4d2e1"  # only in ATL-PH's gold.patch
ATL2_MARK = "acknowledged without change"


@pytest.fixture(scope="module")
def atlas():
    return ca.load(SEQ, [EXTRA])


def _text_under(path: Path) -> str:
    return "\n".join(p.read_text(errors="replace") for p in sorted(path.rglob("*")) if p.is_file())


def test_sequence_loads_with_odyssey_spec():
    seq = spec.load_sequence(SEQ)
    assert seq.id == "atlas-commerce"
    assert seq.environment.base_tree == (SEQ / "environment" / "repo").resolve()


def test_static_checks_pass(atlas):
    assert ca.check(atlas) == []
    assert set(atlas.tickets) >= {"ATL-2", "ATL-PH"}


def test_ordering_layout_state_and_no_lookahead(atlas, tmp_path):
    task = ca.compile_ordering(atlas, design.explicit(["ATL-2", "ATL-PH"]), tmp_path)
    assert task.name == "atlas-commerce__fml-inf-nofb__xa715b8"
    s1, s2 = task / "steps" / "s01-atl-2", task / "steps" / "s02-atl-ph"
    gold2 = (SEQ / "tickets" / "ATL-2" / "gold.patch").read_text()
    assert (s1 / "workdir" / ".odyssey_step" / "state.patch").read_text() == ""
    assert (s2 / "workdir" / ".odyssey_step" / "state.patch").read_text() == gold2
    assert (s2 / "tests" / "start" / "state.patch").read_text() == gold2
    # What reaches the container before or during the agent's turn of step k (workdir and
    # instruction) holds no reference of step k or later; tests/ arrive after the turn but
    # must not hold another ticket's reference either.
    for path in (s1 / "workdir", s1 / "instruction.md", s1 / "tests"):
        text = _text_under(path) if path.is_dir() else path.read_text()
        assert PLACEHOLDER_MARK not in text and ATL2_MARK not in text, path
    for path in (s2 / "workdir", s2 / "instruction.md", s2 / "tests"):
        text = _text_under(path) if path.is_dir() else path.read_text()
        assert PLACEHOLDER_MARK not in text, path
    # The references live only in solution/ (oracle) and in later steps' state.
    assert ATL2_MARK in (s1 / "solution" / "change.patch").read_text()
    assert PLACEHOLDER_MARK in (s2 / "solution" / "change.patch").read_text()
    assert "ATL-PH" not in (s1 / "instruction.md").read_text()
    assert "PLACEHOLDER-REF-7f3a9c" not in _text_under(s1)  # not even ATL-PH's ticket text
    assert "ticket 1 of 2" in (s1 / "instruction.md").read_text()


def test_tokens_are_per_step_and_only_hashed_in_environment(atlas, tmp_path):
    task = ca.compile_ordering(atlas, design.explicit(["ATL-2", "ATL-PH"]), tmp_path)
    tokens = json.loads((task / "environment" / "controller" / "tokens.json").read_text())["tokens"]
    import hashlib
    env_text = _text_under(task / "environment")
    for step in ("s01-atl-2", "s02-atl-ph"):
        setup = (task / "steps" / step / "workdir" / "setup.sh").read_text()
        test = (task / "steps" / step / "tests" / "test.sh").read_text()
        setup_token = re.search(r"^ATLAS_SETUP_TOKEN=(\w+)$", setup, re.M).group(1)
        verify_token = re.search(r"^ATLAS_VERIFY_TOKEN=(\w+)$", test, re.M).group(1)
        assert tokens[hashlib.sha256(setup_token.encode()).hexdigest()] == {"step": step, "kind": "setup"}
        assert tokens[hashlib.sha256(verify_token.encode()).hexdigest()] == {"step": step, "kind": "verify"}
        assert setup_token not in env_text and verify_token not in env_text
        assert verify_token not in _text_under(task / "steps" / step / "workdir")
        assert setup_token not in _text_under(task / "steps" / step / "tests")
    ignore = (task / "environment" / ".dockerignore").read_text()
    assert "controller/tokens.json" in ignore.splitlines()


def test_manifest_is_readable_by_odyssey_account(atlas, tmp_path):
    task = ca.compile_ordering(atlas, design.explicit(["ATL-2", "ATL-PH"]), tmp_path)
    manifest = accounting.load_manifest({"config": {"task": {"path": str(task)}}}, tmp_path, [tmp_path])
    steps = accounting.manifest_steps(manifest, ["s01-atl-2", "s02-atl-ph"])
    assert [(s.ticket, s.position, s.cluster) for s in steps] == [
        ("ATL-2", 1, "orders-consumers"), ("ATL-PH", 2, "placeholder")]
    assert manifest["arm"] == "fml-inf-nofb"
    assert manifest["arm_options"]["code_state"] == "forward-merge-live"


def test_task_toml_per_step_timeouts(atlas, tmp_path):
    task = ca.compile_ordering(atlas, design.explicit(["ATL-PH", "ATL-2"]), tmp_path)
    cfg = tomllib.loads((task / "task.toml").read_text())
    assert [(s["name"], s["agent"]["timeout_sec"], s["verifier"]["timeout_sec"]) for s in cfg["steps"]] == [
        ("s01-atl-ph", 600.0, 300.0), ("s02-atl-2", 3600.0, 600.0)]
    assert cfg["environment"]["network_mode"] == "public"
    test = (task / "steps" / "s02-atl-2" / "tests" / "test.sh").read_text()
    assert "ODYSSEY_RUN_TIMEOUT_SEC=480" in test


def test_generated_scripts_are_valid_bash(atlas, tmp_path):
    task = ca.compile_ordering(atlas, design.explicit(["ATL-2"]), tmp_path)
    for script in task.rglob("*.sh"):
        assert subprocess.run(["bash", "-n", str(script)]).returncode == 0, script
        assert "@@" not in script.read_text(), script


def test_offline_variant_makes_agent_net_internal(atlas, tmp_path):
    task = ca.compile_ordering(atlas, design.explicit(["ATL-2"]), tmp_path, offline=True)
    compose = (task / "environment" / "docker-compose.yaml").read_text()
    assert "internal: true" in compose
    assert task.name.startswith("atlas-commerce__fml-inf-nofb-offline__")


def test_base_manifest_matches_repo(atlas, tmp_path):
    from odyssey import compile as oc
    task = ca.compile_ordering(atlas, design.explicit(["ATL-2"]), tmp_path)
    compiled = (task / "steps" / "s01-atl-2" / "workdir" / ".odyssey_step" / "base.manifest").read_text()
    assert compiled == oc.tree_manifest(SEQ / "environment" / "repo")


def test_validation_plan_conditions(atlas):
    # The subset pool is pinned to the placeholder, so the expectation does not depend on how
    # many real tickets sequence.toml lists.
    steps = ca.validation_plan(atlas, "ATL-2", subset_k=None, seed=0, repeat_reference=2, others=["ATL-PH"])
    conditions = [(s["action"], tuple(s["state_tickets"]), s["expect"]["reward"]) for s in steps]
    assert conditions[:3] == [("nothing", (), 0), ("reference", (), 1), ("reference", (), 1)]
    assert [c[0] for c in conditions[3:7]] == [
        "known-bad:no-created-at", "known-bad:failed-shape", "known-bad:no-report-batch-item-failures",
        "known-bad:unconditional-put"]
    assert conditions[7:] == [("nothing", ("ATL-PH",), 0), ("reference", ("ATL-PH",), 1)]
    assert steps[0]["expect"]["clean_failure"] is True
    assert steps[3]["expect"]["must_fail"] == ["test_end_to_end_fifo_group_ordering",
                                               "test_end_to_end_duplicate_post_is_idempotent"]


def test_subset_sample_is_stated_and_deterministic():
    others = ["A", "B", "C", "D"]
    sample = ca.subset_sample(others, 6, seed=1)
    assert sample[:4] == [("A",), ("B",), ("C",), ("D",)]
    assert sample[4:6] == [("B", "C", "D"), ("A", "C", "D")]
    assert ca.subset_sample(others, 6, seed=1) == sample
    assert len(ca.subset_sample(others, None, seed=0)) == 15


def test_known_bad_solution_is_the_variant(atlas, tmp_path):
    task = ca.compile_validation(atlas, "ATL-2", tmp_path, subset_k=0, seed=0, repeat_reference=1, offline=False)
    manifest = json.loads((task / "odyssey.json").read_text())
    for step in manifest["steps"]:
        solve = (task / "steps" / step["name"] / "solution" / "solve.sh").read_text()
        change = (task / "steps" / step["name"] / "solution" / "change.patch").read_text()
        if step["action"] == "nothing":
            assert change == "" and "ATLAS_DEPLOY=''" in solve
        elif step["action"] == "reference":
            assert change == (SEQ / "tickets" / "ATL-2" / "gold.patch").read_text()
        else:
            name = step["action"].split(":", 1)[1]
            assert change == (SEQ / "tickets" / "ATL-2" / "known_bad" / f"{name}.patch").read_text()
            assert "ATLAS_DEPLOY=orders_core" in solve


def test_disjoint_gold_patches_are_enforced(atlas, tmp_path):
    clash = ca.Atlas(atlas.seq, dict(atlas.tickets))
    fake_dir = tmp_path / "ATL-X"
    (fake_dir / "tests").mkdir(parents=True)
    (fake_dir / "ticket.md").write_text("x\n")
    (fake_dir / "tests" / "run.sh").write_text("#!/bin/sh\n")
    (fake_dir / "tests" / "run.sh").chmod(0o755)
    (fake_dir / "gold.patch").write_text((SEQ / "tickets" / "ATL-2" / "gold.patch").read_text())
    ticket = spec.Ticket("ATL-X", "x", "x", "core", fake_dir / "ticket.md", fake_dir / "gold.patch", fake_dir / "tests")
    clash.tickets["ATL-X"] = ca.AtlasTicket(ticket, {"ticket": {"agent_timeout_sec": 1, "verifier_timeout_sec": 1},
                                                     "grading": {"fail_to_pass": ["t"]}}, fake_dir)
    problems = ca.check(clash)
    assert any("both touch" in p and "ATL-X" in p for p in problems)


def _verdict(tmp_path, exit_code, junit=None):
    results = tmp_path / "results"
    results.mkdir(parents=True, exist_ok=True)
    if junit is not None:
        (results / "junit-main.xml").write_text(junit)
    out = subprocess.run([sys.executable, str(HERE / "grader_lib" / "verdict.py"), "--results", str(results),
                          "--exit", str(exit_code)], capture_output=True, text=True, check=True).stdout
    return json.loads(out)


PASS = '<testsuites><testsuite tests="2"><testcase name="a"/><testcase name="b"/></testsuite></testsuites>'
FAIL = '<testsuites><testsuite tests="2"><testcase name="a"/><testcase name="b"><failure/></testcase></testsuite></testsuites>'
SKIP = '<testsuites><testsuite tests="1"><testcase name="a"><skipped/></testcase></testsuite></testsuites>'


def test_verdict_needs_exit_zero_and_passing_reports(tmp_path):
    assert _verdict(tmp_path, 0, PASS)["reward"] == 1
    assert _verdict(tmp_path / "x", 1, PASS) == {**_verdict(tmp_path / "x", 1, PASS), "reward": 0, "tampered": 0}
    assert _verdict(tmp_path / "y", 1, FAIL)["reward"] == 0


def test_verdict_flags_exit_zero_that_reports_contradict(tmp_path):
    for case, junit in (("none", None), ("failing", FAIL), ("skipped", SKIP), ("garbage", "<not xml")):
        verdict = _verdict(tmp_path / case, 0, junit)
        assert verdict["reward"] == 0 and verdict["tampered"] == 1, (case, verdict)


def test_validation_plan_covers_every_other_ticket(atlas):
    real = [t for t in atlas.tickets if t != "ATL-PH"]
    steps = ca.validation_plan(atlas, "ATL-2", subset_k=None, seed=0, repeat_reference=1,
                               others=[t for t in real if t != "ATL-2"])
    subsets = {tuple(s["state_tickets"]) for s in steps if s["state_tickets"]}
    assert len(subsets) == 2 ** (len(real) - 1) - 1
    for step in steps:
        assert "ATL-2" not in step["state_tickets"]
        assert step["condition"].endswith("+".join(step["state_tickets"]) or "the base")


def test_ticket_toml_labels_must_agree_with_sequence_toml(atlas, tmp_path):
    import dataclasses
    at = atlas.tickets["ATL-6"]
    wrong = ca.AtlasTicket(at.ticket, {**at.config, "ticket": {**at.config["ticket"], "role": "isolated"}}, at.directory)
    problems = ca.check(ca.Atlas(atlas.seq, {**atlas.tickets, "ATL-6": wrong}))
    assert any("ATL-6" in p and "disagrees with sequence.toml" in p for p in problems)
    assert dataclasses.replace(at.ticket).role == "core"


def test_setup_pytest_fail_is_reported_as_failure(tmp_path):
    """atlas_run's pytest entry point: pytest.fail() in a fixture -> <failure>; other setup errors stay <error>."""
    tests = tmp_path / "test_fixture_fail.py"
    tests.write_text(
        "import pytest\n"
        "@pytest.fixture(scope='session')\n"
        "def converged():\n"
        "    pytest.fail('pipeline did not converge')\n"
        "@pytest.fixture\n"
        "def broken():\n"
        "    raise RuntimeError('grader bug')\n"
        "def test_a(converged):\n    pass\n"
        "def test_b(converged):\n    pass\n"
        "def test_c(broken):\n    pass\n"
        "def test_d():\n    pass\n")
    out = tmp_path / "out"
    env = {"ATLAS_OUT": str(out), "PATH": "/usr/bin:/bin"}
    rc = subprocess.run([sys.executable, str(HERE / "grader_lib" / "atlas_run.py"), "pytest", "--name", "t",
                         str(tests)], env=env, capture_output=True, text=True).returncode
    assert rc != 0
    sys.path.insert(0, str(HERE / "grader_lib"))
    import atlas_run
    outcomes = atlas_run.parse_junit(out / "junit-t.xml")
    assert outcomes == {"test_a": "failed", "test_b": "failed", "test_c": "error", "test_d": "passed"}


# --- chain sequences (SPEC section 12) ------------------------------------------------------------

TOY = HERE / "testdata" / "toy-chain"


@pytest.fixture(scope="module")
def toy():
    return ca.load(TOY)


def test_chain_flag_defaults_to_false_and_loads(atlas, toy):
    assert atlas.chain is False and atlas.seq.tool == ""
    assert toy.chain is True and toy.seq.tool == "deploy/deploy.py"
    assert toy.order == ["TOY-1", "TOY-2"]


def test_chain_gold_patches_stack_on_one_file(toy):
    # Both references touch deploy/components/toy_board.py: refused for atlas, required here.
    assert ca.patch_files(toy.tickets["TOY-1"].ticket.gold_patch) & ca.patch_files(toy.tickets["TOY-2"].ticket.gold_patch)
    assert ca.check(toy) == []
    assert ca.state_patch(toy, []) == ""
    start2 = ca.state_patch(toy, ["TOY-1"])
    assert 'OWNER = "board-team"' in start2 and "toy-board-archive" not in start2
    with pytest.raises(SystemExit, match="prefix of the chain"):
        ca.state_patch(toy, ["TOY-2"])


def test_chain_patch_that_does_not_stack_is_refused(toy, tmp_path):
    import dataclasses
    import shutil
    broken = tmp_path / "TOY-2"
    shutil.copytree(TOY / "tickets" / "TOY-2", broken)
    # TOY-2's reference written against the base (as an atlas ticket would be): it cannot apply
    # once TOY-1 has created the file.
    (broken / "gold.patch").write_text((TOY / "tickets" / "TOY-1" / "gold.patch").read_text())
    at = toy.tickets["TOY-2"]
    ticket = dataclasses.replace(at.ticket, gold_patch=broken / "gold.patch")
    problems = ca.check(ca.Atlas(toy.seq, {**toy.tickets, "TOY-2": ca.AtlasTicket(ticket, at.config, broken)}))
    assert any("TOY-2: gold.patch does not apply to the base plus the gold patches before it" in p for p in problems)


def test_chain_refuses_rotation_designs_and_other_orders(toy, tmp_path):
    for design_name in design.DESIGNS:
        with pytest.raises(SystemExit, match="chain sequence"):
            ca.main(["compile", str(TOY), "--out", str(tmp_path), "--design", design_name])
    with pytest.raises(SystemExit, match="chain sequence"):
        ca.compile_ordering(toy, design.explicit(["TOY-2", "TOY-1"]), tmp_path)
    # A prefix of the chain and a single ticket (with its prefix state) are accepted.
    ca.compile_ordering(toy, design.explicit(["TOY-1"]), tmp_path)
    task = ca.compile_ordering(toy, design.explicit(["TOY-2"]), tmp_path)
    step = task / "steps" / "s01-toy-2"
    assert (step / "workdir" / ".odyssey_step" / "state.patch").read_text() == ca.state_patch(toy, ["TOY-1"])
    with pytest.raises(SystemExit, match="needs a chain sequence"):
        ca.compile_paired(ca.load(SEQ), tmp_path)


def test_paired_compile_layout(toy, tmp_path):
    tasks = ca.compile_paired(toy, tmp_path)
    assert [t.name for t in tasks] == ["toy-chain__paired__exp", "toy-chain__paired__fresh-TOY-1",
                                       "toy-chain__paired__fresh-TOY-2"]
    exp, fresh1, fresh2 = tasks
    assert [p.name for p in sorted((exp / "steps").iterdir())] == ["s01-toy-1", "s02-toy-2"]
    assert [p.name for p in sorted((fresh2 / "steps").iterdir())] == ["s01-toy-2"]
    # Same start state and same instruction for ticket k in both arms.
    for rel in ("workdir/.odyssey_step/state.patch", "instruction.md", "tests/start/state.patch"):
        assert (exp / "steps" / "s02-toy-2" / rel).read_text() == (fresh2 / "steps" / "s01-toy-2" / rel).read_text()
        assert (exp / "steps" / "s01-toy-1" / rel).read_text() == (fresh1 / "steps" / "s01-toy-1" / rel).read_text()
    text = (fresh2 / "steps" / "s01-toy-2" / "instruction.md").read_text()
    assert "This is ticket 2 of 2." in text and "command-line tool is `deploy/deploy.py`" in text
    assert "atlas-commerce platform" not in text
    # No look-ahead: nothing of TOY-2's reference or text reaches TOY-1's step before grading.
    for task in (exp, fresh1):
        for part in ("workdir", "instruction.md"):
            path = task / "steps" / "s01-toy-1" / part
            assert "toy-board-archive" not in (_text_under(path) if path.is_dir() else path.read_text())
    manifest = json.loads((fresh2 / "odyssey.json").read_text())
    assert manifest["arm"] == "paired" and manifest["ordering_id"] == "fresh-TOY-2" and manifest["design"] == "paired"
    assert manifest["arm_options"]["paired_arm"] == "fresh"
    assert manifest["steps"][0]["state_tickets"] == ["TOY-1"] and manifest["steps"][0]["chain_position"] == 2
    steps = accounting.manifest_steps(accounting.load_manifest({"config": {"task": {"path": str(exp)}}}, tmp_path,
                                                               [tmp_path]), ["s01-toy-1", "s02-toy-2"])
    assert [(s.ticket, s.position) for s in steps] == [("TOY-1", 1), ("TOY-2", 2)]
    cfg = tomllib.loads((exp / "task.toml").read_text())
    assert [s["agent"]["timeout_sec"] for s in cfg["steps"]] == [600.0, 600.0]
    for script in fresh2.rglob("*.sh"):
        assert subprocess.run(["bash", "-n", str(script)]).returncode == 0, script


def test_atlas_header_is_unchanged(atlas, tmp_path):
    task = ca.compile_ordering(atlas, design.explicit(["ATL-2", "ATL-PH"]), tmp_path)
    first = (task / "steps" / "s01-atl-2" / "instruction.md").read_text().splitlines()[0]
    assert first == ("You will work through 2 tickets on the atlas-commerce platform, one at a time. "
                     "This is ticket 1 of 2.")


def test_regression_list_wiring(toy, tmp_path):
    exp = ca.compile_paired(toy, tmp_path)[0]
    tests1, tests2 = exp / "steps" / "s01-toy-1" / "tests", exp / "steps" / "s02-toy-2" / "tests"
    assert not (tests1 / "regression.json").exists() and not (tests1 / "regression").exists()
    assert json.loads((tests2 / "regression.json").read_text()) == {"TOY-1": ["test_board_queue_tagged"]}
    assert (tests2 / "regression" / "TOY-1" / "test_toy1.py").is_file()
    grading = json.loads((tests2 / "grading.json").read_text())
    assert grading["pass_to_pass"] == ["test_atlas_orders_queue_untouched", "TOY-1:test_board_queue_tagged"]
    assert "atlas_run.py\" regression" in (tests2 / "test.sh").read_text()
    # A regression entry must name an earlier ticket and one of its graded tests.
    at = toy.tickets["TOY-2"]
    for entry, message in (("TOY-2:test_archive_queue_tagged", "earlier ticket"), ("TOY-1:test_nope", "not in TOY-1"),
                           ("no-colon", "earlier ticket")):
        config = {**at.config, "grading": {**at.config["grading"], "regression": [entry]}, "known_bad": []}
        problems = ca.check(ca.Atlas(toy.seq, {**toy.tickets, "TOY-2": ca.AtlasTicket(at.ticket, config, at.directory)}))
        assert any(message in p for p in problems), (entry, problems)


def test_regression_runner_selects_and_prefixes(tmp_path):
    """atlas_run.py regression: only the named tests run, reported as "<ticket>:<test>"; a name that is
    not collected is an error; the status is non-zero unless every named test passed."""
    earlier = tmp_path / "regression" / "T-1"
    earlier.mkdir(parents=True)
    (earlier / "test_earlier.py").write_text(
        "import os\n"
        "def test_keeps():\n    assert os.environ['ATLAS_TICKET_DIR'].endswith('T-1')\n"
        "def test_breaks():\n    assert False\n"
        "def test_not_selected():\n    raise RuntimeError('must not run')\n")
    out = tmp_path / "out"
    grading = tmp_path / "grading.json"
    grading.write_text(json.dumps({"fail_to_pass": [], "pass_to_pass": ["T-1:test_keeps", "T-1:test_breaks",
                                                                         "T-1:test_gone"]}))
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({"T-1": ["test_keeps", "test_breaks", "test_gone"]}))
    env = {"ATLAS_OUT": str(out), "ATLAS_GRADING": str(grading), "PATH": "/usr/bin:/bin"}
    cmd = [sys.executable, str(HERE / "grader_lib" / "atlas_run.py"), "regression", "--plan", str(plan),
           "--root", str(tmp_path / "regression")]
    assert subprocess.run(cmd, env=env, capture_output=True, text=True).returncode == 1
    details = json.loads((out / "details.json").read_text())
    assert details["pass_to_pass"]["outcomes"] == {"T-1:test_keeps": "passed", "T-1:test_breaks": "failed",
                                                   "T-1:test_gone": "error"}
    assert details["other"]["tests"] == 0
    plan.write_text(json.dumps({"T-1": ["test_keeps"]}))
    assert subprocess.run(cmd, env=env, capture_output=True, text=True).returncode == 0
    assert _verdict_dir(out, 0)["reward"] == 1


def _verdict_dir(results, exit_code):
    out = subprocess.run([sys.executable, str(HERE / "grader_lib" / "verdict.py"), "--results", str(results),
                          "--exit", str(exit_code)], capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def test_hints_flag(toy, tmp_path):
    plain = ca.compile_paired(toy, tmp_path / "plain")
    hinted = ca.compile_paired(toy, tmp_path / "hinted", hints=True)
    assert [t.name for t in hinted] == ["toy-chain__paired-hints__exp", "toy-chain__paired-hints__fresh-TOY-1",
                                        "toy-chain__paired-hints__fresh-TOY-2"]
    for task in plain:
        assert "Notes from a teammate" not in _text_under(task / "steps")
    text = (hinted[2] / "steps" / "s01-toy-2" / "instruction.md").read_text()
    assert text.rstrip().endswith((TOY / "tickets" / "TOY-2" / "hints.md").read_text().strip())
    assert "## Notes from a teammate" in text
    assert "must leave the first queue" not in (hinted[1] / "steps" / "s01-toy-1" / "instruction.md").read_text()
    with pytest.raises(SystemExit, match="chain sequences"):
        ca.compile_ordering(ca.load(SEQ), design.explicit(["ATL-2"]), tmp_path / "x", hints=True)


def test_chain_validation_plan(toy):
    steps = ca.validation_plan(toy, "TOY-2", subset_k=None, seed=0, repeat_reference=1)
    assert [(s["action"], s["state_tickets"], s["expect"]["reward"]) for s in steps] == [
        ("nothing", ["TOY-1"], 0), ("reference", ["TOY-1"], 1), ("known-bad:retags-board", ["TOY-1"], 0)]
    assert steps[2]["expect"]["must_fail"] == ["TOY-1:test_board_queue_tagged"]
    with pytest.raises(SystemExit, match="do not apply"):
        ca.validation_plan(toy, "TOY-2", subset_k=3, seed=0, repeat_reference=1)


def test_paired_speedup_scorer(tmp_path):
    sys.path.insert(0, str(ROOT / "scripts" / "analysis"))
    import paired_speedup as ps

    def row(job, ticket, position, reward, work, exception=""):
        return {"job": job, "sequence": "s", "ticket": ticket, "position": str(position), "reward": str(reward),
                "it_delta_net": str(work), "exception": exception, "grader_error": "false"}

    exp = [row("e", "T-1", 1, 1, 100), row("e", "T-2", 2, 1, 50), row("e", "T-3", 3, 1, 25),
           row("e", "T-4", 4, 0, 10), row("e", "T-5", 5, 1, 10, "ApiRateLimitError")]
    fresh = [row("f1", "T-1", 1, 1, 100), row("f2", "T-2", 1, 1, 100), row("f3", "T-3", 1, 1, 100),
             row("f4", "T-4", 1, 1, 100), row("f5", "T-5", 1, 1, 100)]
    summary = ps.summarize(exp, fresh, "it_delta_net")
    assert summary["pairs"] == 2 and summary["placebo_pairs"] == 1
    assert summary["speedup"] == pytest.approx((2 * 4) ** 0.5)       # geometric mean of 2x and 4x
    assert summary["placebo"] == pytest.approx(1.0)
    assert summary["solved_experienced"] == [3, 4] and summary["solved_fresh"] == [5, 5]
    assert summary["dropped"] == {"exp: ApiRateLimitError": 1}
    assert "experience speedup 2.83x" in ps.line(summary)


def test_hint_test_rows_never_reach_the_score():
    """Hint runs are ticket QA: even when a job name matches the pattern, their rows are not read."""
    sys.path.insert(0, str(ROOT / "scripts" / "analysis"))
    import paired_speedup as ps
    rows = [{"job": "m-seq-p1-fresh-t-1", "arm": "paired"}, {"job": "m-hints-seq-p1-fresh-t-1", "arm": "paired-hints"},
            {"job": "m-hints-seq-p1-fresh-t-1", "arm": "paired-hints-offline"},
            {"job": "m-seq-p1-fresh-t-2", "arm": "paired-offline"}]
    assert [r["arm"] for r in ps.arm_rows(rows, "m-*-fresh-*")] == ["paired", "paired-offline"]
    assert ca.paired_label(hints=True) == "paired-hints" and ca.paired_label(True, True) == "paired-hints-offline"
    assert "hints" not in (HERE / "run_paired.py").read_text()


# --- the compose platform (docs/design/PLATFORMS.md) ---------------------------------------------

TOYC = HERE / "testdata" / "toy-compose"
COMPOSE_PLATFORM = HERE / "templates" / "compose" / "odyssey-platform"


@pytest.fixture(scope="module")
def toyc():
    return ca.load(TOYC)


def _copy_toyc(tmp_path):
    import shutil
    dest = tmp_path / "toy-compose"
    shutil.copytree(TOYC, dest, symlinks=True)
    return dest


def test_platform_kinds(atlas, toy, toyc):
    assert atlas.platform.kind == toy.platform.kind == "atlas"
    assert toyc.platform.kind == "compose" and toyc.seq.platform.reset == ("db", "nats")
    assert ca.base_components(toyc.seq) is None and "orders_core" in ca.base_components(atlas.seq)
    assert ca.check(toyc) == []


def test_compose_paired_task_layout(toyc, tmp_path):
    exp, fresh1, fresh2, fresh3, fresh4 = ca.compile_paired(toyc, tmp_path)
    env = exp / "environment"
    platform_dir = env / "odyssey-platform"
    # The platform's trusted files come from the tooling; the guard is atlas's (the same sweep)
    # plus the removal of /etc/ld.so.preload when a verifier starts.
    for name in ("controller.py", "Dockerfile", "guard.py", ".dockerignore", "odyssey-service", "odyssey-reset"):
        assert (platform_dir / name).read_bytes() == (COMPOSE_PLATFORM / name).read_bytes(), name
    atlas_guard = (SEQ / "environment" / "platform" / "guard.py").read_text()
    compose_guard = (platform_dir / "guard.py").read_text()
    assert atlas_guard.split("def sweep(", 1)[1].split("def _record(", 1)[0] in compose_guard
    assert "def _disarm_preload" in compose_guard
    assert json.loads((platform_dir / "platform.json").read_text()) == {"reset": ["db", "nats"],
                                                                         "deploy": "bin/shelfctl deploy",
                                                                         "grade_resets": 1}
    assert not (env / "controller").exists()
    assert "odyssey-platform" in (env / ".dockerignore").read_text().splitlines()
    tokens = json.loads((platform_dir / "tokens.json").read_text())["tokens"]
    assert sorted(v["kind"] for v in tokens.values()) == ["setup"] * 4 + ["verify"] * 4
    step = exp / "steps" / "s02-tc-2"
    setup = (step / "workdir" / "setup.sh").read_text()
    test = (step / "tests" / "test.sh").read_text()
    solve = (step / "solution" / "solve.sh").read_text()
    assert "ATLAS_DEPLOY_COMMAND='bin/shelfctl deploy'" in setup and '"${command[@]}" --all' in setup
    assert "boto3" not in setup and "AWS_SHARED_CREDENTIALS_FILE" not in test and "fetch_identities" in test
    assert "ATLAS_IDENTITIES=" in test and "ctl_request verifier-done" in test
    assert "ATLAS_DEPLOY='schema service'" in solve and "ATLAS_DEPLOY_COMMAND='bin/shelfctl deploy'" in solve
    # Every token is only hashed in the environment, and each script holds only its own kind.
    setup_token = re.search(r"^ATLAS_SETUP_TOKEN=(\w+)$", setup, re.M).group(1)
    verify_token = re.search(r"^ATLAS_VERIFY_TOKEN=(\w+)$", test, re.M).group(1)
    import hashlib
    assert tokens[hashlib.sha256(setup_token.encode()).hexdigest()] == {"step": "s02-tc-2", "kind": "setup"}
    assert tokens[hashlib.sha256(verify_token.encode()).hexdigest()] == {"step": "s02-tc-2", "kind": "verify"}
    assert verify_token not in _text_under(step / "workdir") and setup_token not in _text_under(step / "tests")
    # Compose graders get compose_grader.py, its privilege drop, the grader accounts' fixed uids,
    # the blob store's stdlib client and the shared runner; not the boto3 helper.
    assert sorted(p.name for p in (step / "tests" / "atlas").iterdir()) == [
        "accounts.json", "atlas_pytest.py", "atlas_run.py", "blob_client.py", "compose_grader.py", "database.sql",
        "odyssey_drop.py", "verdict.py"]
    assert json.loads((step / "tests" / "atlas" / "accounts.json").read_text()) == {"shelfgrader": 2001}
    text = (step / "instruction.md").read_text()
    assert "its services and their data are reset and rebuilt" in text and "AWS" not in text
    assert "This is ticket 2 of 4." in text and "command-line tool is `shelfctl`" in text
    # Same start state and instruction in both arms, as on atlas.
    for rel in ("workdir/.odyssey_step/state.patch", "instruction.md", "tests/start/state.patch"):
        assert (step / rel).read_text() == (fresh2 / "steps" / "s01-tc-2" / rel).read_text()
    for task in (exp, fresh1, fresh2, fresh3, fresh4):
        for script in task.rglob("*.sh"):
            assert subprocess.run(["bash", "-n", str(script)]).returncode == 0, script
            assert "@@" not in script.read_text(), script


def test_compose_offline_and_noguard(toyc, tmp_path):
    task = ca.compile_ordering(toyc, design.explicit(["TC-1"]), tmp_path, offline=True, guard=False)
    compose = (task / "environment" / "docker-compose.yaml").read_text()
    assert "  agent_net:  # atlas:agent_net (--offline: no internet)\n    internal: true\n" in compose
    assert '    command: ["sleep", "infinity"]  # --unsafe-no-guard\n' in compose
    assert "/opt/odyssey-platform/guard.py\"]" not in compose


@pytest.mark.parametrize("edit, message", [
    (lambda d: (d / "environment" / "platform" / "credentials").chmod(0o644), "credentials hook is missing"),
    (lambda d: (d / "environment" / "odyssey-platform").mkdir(), "reserved for the platform files"),
    (lambda d: _replace(d, '"/opt/odyssey-platform/guard.py"]', '"/bin/other"]'), "main must run the platform's guard"),
    (lambda d: _replace(d, "    network_mode: none\n", ""), "must have network_mode: none"),
    (lambda d: _replace(d, "      - shared:/shared:ro\n", "      - shared:/shared:ro\n      - /var/run/docker.sock:/var/run/docker.sock\n"),
     "main may not mount the Docker socket"),
    (lambda d: _replace(d, "\n  db:\n", "\n  database:\n"), "no service 'db'"),
    (lambda d: _replace(d, "      - shared:/shared:ro\n", "      - shared:/shared\n"), "mount the shared volume read-only"),
    (lambda d: _replace(d, "      - NATS_URL=nats://nats:4222\n", "      - NATS_URL=nats://nats:4222\n      - LD_PRELOAD=/x.so\n"),
     "may not preload libraries"),
    (lambda d: _replace_in(d / "environment" / "Dockerfile", "useradd --uid 2001", "useradd --uid 2002"),
     "create the grader account shelfgrader with uid 2001"),
])
def test_compose_static_checks(tmp_path, edit, message):
    seq_dir = _copy_toyc(tmp_path)
    edit(seq_dir)
    with pytest.raises(SystemExit) as info:
        ca.load(seq_dir)
    assert message in str(info.value)


def _replace(seq_dir, old, new):
    _replace_in(seq_dir / "environment" / "docker-compose.yaml", old, new)


def _replace_in(path, old, new):
    text = path.read_text()
    assert old in text, old
    path.write_text(text.replace(old, new, 1))


_BLOB_SERVICE = ("  blob:\n    build:\n      context: .\n      target: blob\n      additional_contexts:\n"
                 "        blobstore: ./odyssey-platform/blobstore\n{extra}    healthcheck:\n"
                 "      test: [\"CMD\", \"/usr/local/bin/blobstore\", \"health\"]\n\nvolumes:\n")


@pytest.mark.parametrize("extra, messages", [
    ("    read_only: true\n    tmpfs:\n      - /data:size=512m,uid=65532\n      - /run/blob:size=1m,uid=65532\n", []),
    ("    tmpfs:\n      - /data:size=512m,uid=65532\n      - /run/blob\n", ["blob (the platform blob store) must be read_only"]),
    ("    read_only: true\n    tmpfs:\n      - /data\n", ["blob (the platform blob store) needs tmpfs /run/blob"]),
])
def test_compose_check_blob_store_service(tmp_path, extra, messages):
    """A service built from the platform blob store must be read-only with tmpfs /data and /run/blob."""
    seq_dir = _copy_toyc(tmp_path)
    _replace(seq_dir, "\nvolumes:\n", "\n" + _BLOB_SERVICE.format(extra=extra))
    if not messages:
        assert "blob" in ca.load(seq_dir).seq.environment.context.joinpath("docker-compose.yaml").read_text()
        return
    with pytest.raises(SystemExit) as info:
        ca.load(seq_dir)
    assert all(m in str(info.value) for m in messages)


def test_compose_services_reader():
    import platforms
    text = ("version: 1\nservices:\n  # a comment\n  main:\n    image: x\n\n  db:  # Postgres\n    tmpfs:\n"
            "      - /data\nvolumes:\n  shared:\n")
    services = platforms.compose_services(text)
    assert list(services) == ["main", "db"]
    assert services["db"] == "    tmpfs:\n      - /data\n"


def test_compose_controller_protocol(tmp_path, monkeypatch):
    """The controller's token rules, without Docker: kinds, order, once per step."""
    import hashlib
    import importlib.util
    config, ctl = tmp_path / "config", tmp_path / "ctl"
    config.mkdir()
    ctl.mkdir()
    tokens = {hashlib.sha256(b"set-1").hexdigest(): {"step": "s01", "kind": "setup"},
              hashlib.sha256(b"ver-1").hexdigest(): {"step": "s01", "kind": "verify"}}
    (config / "tokens.json").write_text(json.dumps({"version": 1, "tokens": tokens}))
    (config / "platform.json").write_text(json.dumps({"reset": ["db"]}))
    monkeypatch.setenv("ODYSSEY_CONFIG_DIR", str(config))
    monkeypatch.setenv("ODYSSEY_CTL_DIR", str(ctl))
    spec_ = importlib.util.spec_from_file_location("odyssey_controller", COMPOSE_PLATFORM / "controller.py")
    module = importlib.util.module_from_spec(spec_)
    spec_.loader.exec_module(module)
    controller = module.Controller()
    calls = []
    monkeypatch.setattr(controller, "reset", lambda step, keep: calls.append(("reset", step)) or {"ok": True})
    monkeypatch.setattr(controller, "verifier_creds", lambda step: calls.append(("creds", step)) or {"ok": True})
    monkeypatch.setattr(controller, "verifier_done", lambda step: calls.append(("done", step)) or {"ok": True})
    handle = lambda op, token: controller.handle({"op": op, "token": token}, set())  # noqa: E731
    assert handle("reset", "ver-1")["error"] == "invalid token"           # a verify token cannot reset
    assert handle("verifier-creds", "set-1")["error"] == "invalid token"  # nor a setup token grade
    assert handle("verifier-done", "ver-1")["error"] == "verifier-done before verifier-creds"
    assert handle("reset", "nope")["error"] == "invalid token"
    assert handle("reset", "set-1") == {"ok": True}
    assert handle("reset", "set-1")["error"] == "reset already done for this step"
    assert handle("verifier-creds", "ver-1") == {"ok": True} and handle("verifier-done", "ver-1") == {"ok": True}
    assert handle("verifier-creds", "ver-1")["error"] == "verifier-creds already done for this step"
    assert calls == [("reset", "s01"), ("creds", "s01"), ("done", "s01")]
    assert module._ts("2026-12-04T19:05:09.5Z") < module._ts("2026-12-04T19:05:09.123456789Z") + 1
    assert module._ts("2026-12-04T19:05:09.123456789Z") == pytest.approx(module._ts("2026-12-04T19:05:09.123456Z"))
    assert module._ts("2026-12-04T20:05:09+01:00") == module._ts("2026-12-04T19:05:09Z")
    with pytest.raises(RuntimeError, match="survives a restart"):
        module.check_resettable("db", {"Mounts": [{"Type": "volume", "Destination": "/data"}],
                                       "Config": {"Healthcheck": {"Test": ["CMD", "true"]}}})
    with pytest.raises(RuntimeError, match="no healthcheck"):
        module.check_resettable("db", {"Mounts": [], "Config": {}})
    module.check_resettable("db", {"Mounts": [{"Type": "bind", "RW": False, "Destination": "/init"}],
                                   "Config": {"Healthcheck": {"Test": ["CMD", "true"]}}})


def test_compose_grader_identities_and_environment(tmp_path, monkeypatch):
    sys.path.insert(0, str(HERE / "templates" / "compose"))
    import compose_grader as cg
    (tmp_path / "verifier").mkdir()
    (tmp_path / "verifier" / "credentials.env").write_text("# grader\nPGUSER=verifier\nPGPASSWORD=a=b\n\n")
    monkeypatch.setenv("ATLAS_IDENTITIES", str(tmp_path))
    monkeypatch.setenv("ATLAS_OUT", "/secret/results")
    monkeypatch.setenv("PYTHONPATH", "/x")
    assert cg.identity("verifier") == {"PGUSER": "verifier", "PGPASSWORD": "a=b"}
    env = cg.repo_env("verifier", {"EXTRA": "1"}, home=tmp_path)
    assert env["PGUSER"] == "verifier" and env["EXTRA"] == "1" and env["HOME"] == str(tmp_path)
    assert not any(k.startswith(("ATLAS_", "PYTHON")) for k in env)
    assert "PGUSER" not in cg.repo_env(None, home=tmp_path)


def test_devstack_picks_the_platform(tmp_path):
    import devstack
    atlas_stack = devstack.make_stack(TOY, None, None)
    assert type(atlas_stack) is devstack.Stack
    assert atlas_stack.work == (ROOT / "build" / "devstack" / "atlasdev-toy-chain").resolve()
    compose_stack = devstack.make_stack(TOYC, tmp_path, None)
    assert type(compose_stack) is devstack.ComposeStack
    assert compose_stack.work == tmp_path.resolve() / "atlasdev-toy-compose"


def test_devstack_compose_work_dir_stays_out_of_icloud(tmp_path, monkeypatch):
    import devstack
    monkeypatch.setattr(devstack.sys, "platform", "darwin")
    monkeypatch.setattr(devstack.Path, "home", staticmethod(lambda: tmp_path))
    for synced in ("Documents", "Desktop"):
        with pytest.raises(SystemExit, match="iCloud"):
            devstack.compose_work_dir(tmp_path / synced / "work")
    assert devstack.compose_work_dir(tmp_path / "elsewhere") == (tmp_path / "elsewhere").resolve()


def test_devstack_environment_digest_ignores_only_the_tokens(toyc, tmp_path):
    import devstack
    a, b = (ca.compile_validation(toyc, "TC-1", tmp_path / n, subset_k=0, seed=0, repeat_reference=1, offline=False)
            for n in ("a", "b"))
    tokens = "environment/odyssey-platform/tokens.json"
    assert (a / tokens).read_text() != (b / tokens).read_text()
    assert devstack.env_digest(a) == devstack.env_digest(b)
    (b / "environment" / "repo" / "README.md").write_text("changed\n")
    assert devstack.env_digest(a) != devstack.env_digest(b)


# --- compose platform: what relaybox asks of it (docs/design/relaybox/SEQUENCE.md) ----------------

def test_compose_oracle_deploys_components_one_by_one_in_order(tmp_path):
    """[reference].deploy runs as one `<deploy> --component NAME` per entry, in the listed order,
    stopping at the first that fails (so `ops` can follow what it needs)."""
    import platforms
    calls = tmp_path / "calls.log"
    fake = tmp_path / "deploy"
    fake.write_text(f'#!/bin/sh\necho "$*" >> {calls}\n[ "$3" != "$FAIL_AT" ]\n')   # $3: the component
    fake.chmod(0o755)
    solve = tmp_path / "solution" / "solve.sh"
    ca.write_script(solve, "solve.sh", {"ATLAS_WORKDIR": str(tmp_path), "ATLAS_ACTION": "reference",
                                        "ATLAS_DEPLOY": "schema ops service", "ATLAS_DEPLOY_COMMAND": f"{fake} deploy"},
                    platforms.COMPOSE.template_dirs)
    (solve.parent / "change.patch").write_text("")
    assert subprocess.run(["bash", str(solve)], capture_output=True).returncode == 0
    assert calls.read_text().splitlines() == ["deploy --component schema", "deploy --component ops",
                                              "deploy --component service"]
    calls.unlink()
    failed = subprocess.run(["bash", str(solve)], capture_output=True, env={**os.environ, "FAIL_AT": "ops"})
    assert failed.returncode != 0
    assert calls.read_text().splitlines() == ["deploy --component schema", "deploy --component ops"]


def test_grading_reset_is_per_ticket_on_both_platforms(toyc, tmp_path, atlas):
    exp = ca.compile_paired(toyc, tmp_path / "c")[0]
    flags = {step.name: re.search(r"^ODYSSEY_GRADE_RESET=(\d)$", (step / "tests" / "test.sh").read_text(), re.M).group(1)
             for step in sorted((exp / "steps").iterdir())}
    assert flags == {"s01-tc-1": "0", "s02-tc-2": "0", "s03-tc-3": "1", "s04-tc-4": "0"}
    test_sh = (exp / "steps" / "s03-tc-3" / "tests" / "test.sh").read_text()
    assert "reset_services && fetch_identities && make_run_home && clean_start refetch_identities" in test_sh
    assert "ATLAS_RUN_HOME=" in test_sh
    task = ca.compile_ordering(atlas, design.explicit(["ATL-2"]), tmp_path / "a")
    atlas_test_sh = (task / "steps" / "s01-atl-2" / "tests" / "test.sh").read_text()
    assert re.search(r"^ODYSSEY_GRADE_RESET=0$", atlas_test_sh, re.M)
    assert "reset_services && fetch_grader_key && clean_start fetch_grader_key" in atlas_test_sh
    at = toyc.tickets["TC-1"]
    for value, message in (("yes", "must be true or false"),):
        config = {**at.config, "grading": {**at.config["grading"], "reset_services": value}}
        problems = ca.check(ca.Atlas(toyc.seq, {**toyc.tickets, "TC-1": ca.AtlasTicket(at.ticket, config, at.directory)}))
        assert any(message in p for p in problems), problems
    a2 = atlas.tickets["ATL-2"]
    config = {**a2.config, "grading": {**a2.config["grading"], "reset_services": True}}
    assert ca.check(ca.Atlas(atlas.seq, {**atlas.tickets, "ATL-2": ca.AtlasTicket(a2.ticket, config, a2.directory)})) == []


def test_compose_controller_grade_reset_rules(tmp_path, monkeypatch):
    import hashlib
    import importlib.util
    config, ctl = tmp_path / "config", tmp_path / "ctl"
    config.mkdir()
    ctl.mkdir()
    tokens = {hashlib.sha256(b"set-1").hexdigest(): {"step": "s01", "kind": "setup"},
              hashlib.sha256(b"ver-1").hexdigest(): {"step": "s01", "kind": "verify"},
              hashlib.sha256(b"ver-2").hexdigest(): {"step": "s02", "kind": "verify"}}
    (config / "tokens.json").write_text(json.dumps({"version": 1, "tokens": tokens}))
    (config / "platform.json").write_text(json.dumps({"reset": ["db", "nats"]}))
    monkeypatch.setenv("ODYSSEY_CONFIG_DIR", str(config))
    monkeypatch.setenv("ODYSSEY_CTL_DIR", str(ctl))
    spec_ = importlib.util.spec_from_file_location("odyssey_controller2", COMPOSE_PLATFORM / "controller.py")
    module = importlib.util.module_from_spec(spec_)
    spec_.loader.exec_module(module)
    controller = module.Controller()
    calls = []
    for op in ("reset", "grade_reset", "verifier_creds", "verifier_done"):
        monkeypatch.setattr(controller, op, lambda *a, op=op, **k: calls.append((op, a[0])) or {"ok": True})
    handle = lambda op, token: controller.handle({"op": op, "token": token}, set())  # noqa: E731
    assert handle("grade-reset", "set-1")["error"] == "invalid token"      # only with a verify token
    assert handle("grade-reset", "ver-1") == {"ok": True}
    assert handle("grade-reset", "ver-1")["error"] == "grade-reset already done for this step"
    assert handle("verifier-creds", "ver-2") == {"ok": True}
    assert handle("grade-reset", "ver-2")["error"] == "grade-reset after verifier-creds"
    assert calls == [("grade_reset", "s01"), ("verifier_creds", "s02")]
    lap = module.Laps()
    lap("a")
    assert set(lap.total()) == {"a", "total"}


def _compose_grader(monkeypatch, accounts=None, tmp_path=None):
    """compose_grader for a host test: launches go through a stand-in that runs the command as the
    test's own user (nothing can be dropped to an account outside a container; the real drop is
    tested in test_compose_privilege_drop_in_a_tampered_container), and `accounts` as the
    sequence's grader accounts."""
    sys.path.insert(0, str(HERE / "templates" / "compose"))
    import compose_grader as cg

    def launch(command, user, *, env, cwd, log=None, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
               stderr=subprocess.DEVNULL, text=False):
        cg._ids(user)
        if log is None:
            return subprocess.Popen(command, env=env, cwd=cwd, stdin=stdin, stdout=stdout, stderr=stderr,
                                    start_new_session=True, text=text)
        with open(log, "ab") as handle:
            return subprocess.Popen(command, env=env, cwd=cwd, stdin=stdin, stdout=handle, stderr=handle,
                                    start_new_session=True)
    monkeypatch.setattr(cg, "_launch", launch)
    if accounts is not None:
        path = tmp_path / "accounts.json"
        path.write_text(json.dumps(accounts))
        monkeypatch.setattr(cg, "ACCOUNTS_FILE", path)
    return cg


def test_compose_grader_run_home_caches_and_accounts(tmp_path, monkeypatch):
    cg = _compose_grader(monkeypatch)
    monkeypatch.delenv("ATLAS_RUN_HOME", raising=False)
    with pytest.raises(RuntimeError, match="ATLAS_RUN_HOME"):
        cg.run_home()
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("ATLAS_RUN_HOME", str(home))
    warm = tmp_path / "warm"
    (warm / "ab").mkdir(parents=True)
    (warm / "ab" / "entry").write_text("object")
    seeded = cg.seed_cache(warm, "gocache")
    assert seeded == home / ".seeded" / "gocache" and (seeded / "ab" / "entry").read_text() == "object"
    (warm / "ab" / "entry").write_text("changed")
    assert (cg.seed_cache(warm, "gocache") / "ab" / "entry").read_text() == "object"   # copied once per run
    missing = tmp_path / "duckdb-home"
    env = cg.repo_env(None, {"HOME": str(missing), "GOFLAGS": "-mod=readonly"})
    assert env["HOME"] == str(missing) and missing.is_dir() and env["GOFLAGS"] == "-mod=readonly"
    private = cg.private_dir(os.environ.get("USER") or "nobody") if os.geteuid() == 0 else cg.private_dir("nobody")
    assert private.stat().st_mode & 0o777 == 0o700
    __import__("shutil").rmtree(private)
    tree = tmp_path / "tree"
    tree.mkdir()
    code, output = cg.run_repo("sh", "-c", 'echo "$HOME"', identity=None, tree=tree, home=home)
    assert code == 0 and output.strip() == str(home) and home.is_dir()    # a given HOME is kept
    proc = cg.spawn("sh", "-c", 'echo "$HOME" "$EXTRA"; sleep 30', identity=None, env={"EXTRA": "x"})
    cg.wait_until(lambda: "x" in cg.log_tail(proc), 10, "the spawned process to start")
    cg.stop(proc)
    assert proc.poll() is not None


def test_compose_grader_scratch_is_prefixed_and_cleaned(tmp_path, monkeypatch):
    """GRADER-SCRATCH-AUDIT.md: every directory the helpers make is /tmp/odyssey-grade-*, and spawn()'s
    own HOME goes with stop() (its log still readable through log_tail)."""
    import shutil
    cg = _compose_grader(monkeypatch)
    made = [cg.scratch(), cg.repo_copy(source=tmp_path).parent]
    try:
        assert all(p.parent == Path("/tmp") and p.name.startswith("odyssey-grade-") for p in made), made
        assert cg.repo_copy.odyssey_grade and cg.scratch.odyssey_grade    # per-sequence shims stand down
        proc = cg.spawn("sh", "-c", "echo started; sleep 30", identity=None)
        assert proc.home.name.startswith("odyssey-grade-scratch-")
        cg.wait_until(lambda: "started" in cg.log_tail(proc), 10, "the spawned process to start")
        cg.stop(proc)
        assert not proc.home.exists() and "started" in cg.log_tail(proc)
        kept = tmp_path / "kept-home"
        kept.mkdir()
        proc = cg.spawn("sh", "-c", "sleep 30", identity=None, home=kept)
        cg.stop(proc)
        assert kept.is_dir()                                              # a HOME it was given stays
    finally:
        for p in made:
            shutil.rmtree(p, ignore_errors=True)


def test_atlas_run_tool_removes_its_own_copy(tmp_path, monkeypatch):
    import types
    sys.path.insert(0, str(HERE / "grader_lib"))
    if "boto3" not in sys.modules:
        try:
            import boto3  # noqa: F401
        except ImportError:   # run_tool never reaches AWS; stand-ins let the module load on a bare host
            monkeypatch.setitem(sys.modules, "boto3", types.ModuleType("boto3"))
            config = types.ModuleType("botocore.config")
            config.Config = lambda **kwargs: None
            monkeypatch.setitem(sys.modules, "botocore", types.ModuleType("botocore"))
            monkeypatch.setitem(sys.modules, "botocore.config", config)
    import atlas_grader as ag
    copies = []

    def run_as_nobody(command, *, cwd, env, timeout):
        copies.append(Path(cwd))
        assert Path(cwd).is_dir() and Path(cwd).parent.name.startswith("odyssey-grade-copy-")
        return 0, ""
    monkeypatch.setattr(ag, "run_as_nobody", run_as_nobody)
    monkeypatch.setenv("ATLAS_REPO", str(tmp_path))
    assert ag.run_tool("x") == (0, "") and not copies[-1].parent.exists()
    given = ag.repo_copy()
    try:
        ag.run_tool("x", tree=given)
        assert given.is_dir()                                             # the caller's copy stays
    finally:
        import shutil
        shutil.rmtree(given.parent, ignore_errors=True)


def test_lib_scrub_removes_the_prefix_and_lists_what_is_new(tmp_path):
    shared, other = tmp_path / "tmp", tmp_path / "shm"
    shared.mkdir(), other.mkdir()
    (shared / "agent-notes").mkdir()
    (shared / "agent-notes" / "a.txt").write_text("mine")
    script = (HERE / "templates" / "lib_scrub.sh").read_text() + f"""
list_shared_tmp > {tmp_path}/before
mkdir -p {shared}/odyssey-grade-copy-1/repo {shared}/x {shared}/x/y {shared}/x-y {other}/sem
echo n > {shared}/agent-notes/new.txt
scrub_grader_scratch
new_shared_tmp {tmp_path}/before
"""
    env = {**os.environ, "ODYSSEY_SCRATCH_ROOT": str(shared), "ODYSSEY_SHARED_TMP_DIRS": f"{shared} {other}",
           "ODYSSEY_GRADER_UIDS": "2001 2002"}
    done = subprocess.run(["bash", "-euo", "pipefail", "-c", script], env=env, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    # Bytewise order, only the top of each new tree ("x-y" sorts between "x" and "x/y").
    assert done.stdout.split() == [str(other / "sem"), str(shared / "agent-notes" / "new.txt"), str(shared / "x"),
                                   str(shared / "x-y")]
    assert not (shared / "odyssey-grade-copy-1").exists() and (shared / "agent-notes" / "a.txt").is_file()


def test_step_scripts_scrub_and_unpack_with_new_times(toy, toyc, tmp_path):
    for root, uids in ((ca.compile_paired(toyc, tmp_path / "c")[0], "2001"),
                       (ca.compile_paired(toy, tmp_path / "a")[0], "")):
        for step in sorted((root / "steps").iterdir()):
            setup = (step / "workdir" / "setup.sh").read_text()
            test = (step / "tests" / "test.sh").read_text()
            assert 'tar -xzmf "$ODYSSEY_BASE_TARBALL" -C "$ODYSSEY_WORKDIR"' in setup
            for text in (setup, test):
                assert f"ODYSSEY_GRADER_UIDS={uids or chr(39) * 2}\n" in text and "scrub_grader_scratch() {" in text
            assert "    scrub_grader_scratch\n" in setup.split("scrub_outside_tree() {", 1)[1].split("\n}", 1)[0]
            assert 'list_shared_tmp > "$WORK/shared-tmp.before"' in test and '"scratch_left":' in test


def test_odyssey_service_helper(tmp_path):
    """The hook helper: `write` passes the content as an argument of docker exec (never stdin),
    `signal` waits for the log line that says the reload worked."""
    calls = tmp_path / "docker.log"
    fake = tmp_path / "docker"
    fake.write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >> {calls}\n'
                    'case "$1" in ps) echo cid123 ;; logs) echo "[INF] Reloaded server configuration" >&2 ;; esac\n')
    fake.chmod(0o755)
    helper = COMPOSE_PLATFORM / "odyssey-service"
    env = {**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}", "ODYSSEY_PROJECT": "p"}
    done = subprocess.run([sys.executable, str(helper), "write", "nats", "/run/nats/auth.conf"], input="users = []",
                          env=env, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    lines = calls.read_text().splitlines()
    assert lines[0].startswith("ps -q --filter label=com.docker.compose.project=p")
    assert lines[1].startswith("exec cid123 sh -c ") and lines[1].endswith("users = [] /run/nats/auth.conf 0600")
    done = subprocess.run([sys.executable, str(helper), "signal", "nats", "HUP", "--wait-log", "Reloaded server",
                           "--timeout", "5"], env=env, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert any(line == "kill --signal HUP cid123" for line in calls.read_text().splitlines())
    done = subprocess.run([sys.executable, str(helper), "signal", "nats", "HUP", "--wait-log", "never logged",
                           "--timeout", "1"], env=env, capture_output=True, text=True)
    assert done.returncode != 0 and "no log line matching" in done.stderr


# --- compose platform: what the web pilot asks of it (docs/design/workdock/REVIEW-2.md) -------------

def test_compose_run_homes_browser_and_scratch_database_guards(tmp_path, monkeypatch):
    import getpass
    me = getpass.getuser()
    cg = _compose_grader(monkeypatch, {me: os.getuid()}, tmp_path)
    monkeypatch.delenv("ATLAS_RUN_HOMES", raising=False)
    with pytest.raises(RuntimeError, match="ATLAS_RUN_HOMES"):
        cg.run_home(me)
    homes = tmp_path / "homes"
    homes.mkdir(mode=0o755)
    monkeypatch.setenv("ATLAS_RUN_HOMES", str(homes))
    with pytest.raises(ValueError, match="unprivileged"):
        cg.run_home("root")
    home = cg.run_home(me)                                   # a grader account's private run home
    assert home == homes / me and home.stat().st_mode & 0o777 == 0o700 and cg.run_home(me) == home
    home.chmod(0o755)
    with pytest.raises(RuntimeError, match="open to other accounts"):
        cg.run_home(me)
    home.chmod(0o700)
    warm = tmp_path / "warm"
    warm.mkdir()
    (warm / "entry").write_text("x")
    assert cg.seed_cache(warm, "c", user=me) == home / ".seeded" / "c"
    for origin in ("http://example.com:80", "http://10.0.0.5:8080", "http://db:5432"):
        with pytest.raises(ValueError, match="loopback only"):
            with cg.browser(origin, user=me):
                pass
    with pytest.raises(ValueError, match="dedicated account"):
        with cg.browser("http://127.0.0.1:8080", user="nobody"):
            pass
    assert cg._same_origin("ws://127.0.0.1:8080/live", "http://127.0.0.1:8080")
    assert not cg._same_origin("http://127.0.0.1:8081/", "http://127.0.0.1:8080")
    with pytest.raises(RuntimeError, match="database_init"):
        cg.scratch_database("probe", user=me)                 # no database.sql beside the module here


def test_compose_controller_without_reset_services(tmp_path, monkeypatch):
    """[platform].reset = []: a reset restarts nothing and only issues a new builder identity."""
    import importlib.util
    config, ctl, shared = tmp_path / "config", tmp_path / "ctl", tmp_path / "shared"
    for directory in (config, ctl, shared):
        directory.mkdir()
    (config / "tokens.json").write_text(json.dumps({"version": 1, "tokens": {}}))
    (config / "platform.json").write_text(json.dumps({"reset": []}))
    for key, value in (("ODYSSEY_CONFIG_DIR", config), ("ODYSSEY_CTL_DIR", ctl), ("ODYSSEY_SHARED_DIR", shared)):
        monkeypatch.setenv(key, str(value))
    spec_ = importlib.util.spec_from_file_location("odyssey_controller3", COMPOSE_PLATFORM / "controller.py")
    module = importlib.util.module_from_spec(spec_)
    spec_.loader.exec_module(module)
    commands = []
    monkeypatch.setattr(module, "run", lambda args, **kw: commands.append(args))
    monkeypatch.setattr(module, "project_containers", lambda: {"main": "c1"})
    monkeypatch.setattr(module, "issue", lambda who: {"credentials.env": (b"X=1\n", 0o600)})
    answer = module.Controller().reset("s01", set())
    assert answer["ok"] and not commands                      # no docker restart
    assert (shared / "agent" / "credentials.env").read_text() == "X=1\n"


def test_compose_database_init_and_main_hardening(toyc, tmp_path):
    exp = ca.compile_paired(toyc, tmp_path / "t")[0]
    shipped = exp / "steps" / "s01-tc-1" / "tests" / "atlas" / "database.sql"
    assert shipped.read_text() == (TOYC / "environment" / "platform" / "initdb" / "10-database.sql").read_text()
    assert (exp / "environment" / "odyssey-platform" / "seccomp-browser.json").is_file()
    for case, (old, new, message) in enumerate((
            ("seccomp=${CONTEXT_DIR}/odyssey-platform/seccomp-browser.json", "seccomp=unconfined", "privileged or unconfined"),
            ("seccomp=${CONTEXT_DIR}/odyssey-platform/seccomp-browser.json", "seccomp=${CONTEXT_DIR}/mine.json",
             "seccomp profile may only be the platform's"),
            ("    init: false\n", "    init: false\n    privileged: true\n", "privileged or unconfined"))):
        seq_dir = _copy_toyc(tmp_path / f"case{case}")
        _replace(seq_dir, old, new)
        with pytest.raises(SystemExit, match=message):
            ca.load(seq_dir)
    seq_dir = _copy_toyc(tmp_path / "noinit")
    (seq_dir / "environment" / "platform" / "initdb" / "10-database.sql").rename(seq_dir / "moved.sql")
    with pytest.raises(SystemExit, match="database_init"):
        ca.load(seq_dir)


# --- compose platform: the privilege drop (docs/design/duckhouse/REVIEW-4.md, PLATFORMS.md) --------

def test_compose_privilege_drop_fails_closed(tmp_path, monkeypatch):
    """Nothing runs unless it could be dropped to a fixed numeric account and checked: not as a
    non-root grader, not with /etc/ld.so.preload, not as root or an undeclared account, and the
    grader's identity never as nobody."""
    sys.path.insert(0, str(HERE / "templates" / "compose"))
    import compose_grader as cg
    path = tmp_path / "accounts.json"
    path.write_text(json.dumps({"probe": 2001, "nobody": 0}))
    monkeypatch.setattr(cg, "ACCOUNTS_FILE", path)
    assert cg.accounts() == {"probe": 2001, "nobody": 65534}        # nobody is the platform's 65534, always
    assert cg._ids("probe") == (2001, 2001)
    with pytest.raises(ValueError, match="never run anything as root"):
        cg._ids("root")
    with pytest.raises(RuntimeError, match=r"declare it in \[platform\].accounts"):
        cg._ids("shelfgrader")
    if os.geteuid() != 0:
        with pytest.raises(RuntimeError, match="this one is not root"):
            cg._launch(["true"], "nobody", env={}, cwd=tmp_path)
    monkeypatch.setattr(cg.os, "geteuid", lambda: 0)
    monkeypatch.setattr(cg._drop, "preload_problem", lambda: "/etc/ld.so.preload exists: ...")
    with pytest.raises(RuntimeError, match="ld.so.preload"):
        cg._launch(["true"], "nobody", env={}, cwd=tmp_path)
    with pytest.raises(ValueError, match="never handed to `nobody`"):
        cg.run("psql", user="nobody", identity="verifier")
    with pytest.raises(ValueError, match="never handed to `nobody`"):
        cg.spawn("psql", identity="verifier")
    # The checks of a dropped process, as /proc/<pid>/status shows it.
    good = {"Uid": "2001\t2001\t2001\t2001", "Gid": "2001\t2001\t2001\t2001", "Groups": "", "CapInh": "0" * 16,
            "CapPrm": "0" * 16, "CapEff": "0" * 16, "CapBnd": "000001ffffffffff", "CapAmb": "0" * 16, "NoNewPrivs": "1"}
    assert cg._drop.credential_problems(good, 2001, 2001) == []
    for key, value, word in (("Uid", "2001\t0\t2001\t2001", "Uid"), ("Groups", "0", "supplementary"),
                             ("CapEff", "0000000000000080", "CapEff"), ("CapInh", "00000000a80425fb", "CapInh"),
                             ("NoNewPrivs", "0", "NoNewPrivs"), ("CapAmb", None, "CapAmb")):
        status = {k: v for k, v in {**good, key: value}.items() if v is not None}
        assert any(word in problem for problem in cg._drop.credential_problems(status, 2001, 2001)), key
    assert cg._browser_problems("refused: /etc/ld.so.preload exists", 2001, 2001) == ["refused: /etc/ld.so.preload exists"]
    assert cg._browser_problems("", 2001, 2001) == ["the privilege drop wrote no report"]


def test_odyssey_drop_refuses_what_it_cannot_do(tmp_path):
    """The helper itself fails closed: never root, and it refuses (126) when it cannot drop."""
    helper = HERE / "templates" / "compose" / "odyssey_drop.py"
    status = tmp_path / "status"
    cases = [(["--uid", "0", "--gid", "0"], "never root", True), (["--uid", "65534"], "required", False)]
    if os.geteuid() != 0:   # an ordinary user cannot drop to another account at all
        cases.append((["--uid", "65534", "--gid", "65534"], "refused", True))
    for args, reason, reported in cases:
        status.write_text("")
        done = subprocess.run([sys.executable, "-I", "-S", "-B", str(helper), *args, "--status-file", str(status),
                               "--", "touch", str(tmp_path / "ran")], capture_output=True, text=True)
        assert done.returncode == 126 and reason in done.stderr, (args, done.stderr)
        assert status.read_text().startswith("refused: ") == reported, (args, status.read_text())
        assert not (tmp_path / "ran").exists()


PROBE_IMAGE = "python:3.11-slim@sha256:07d4824036af339fa1b6ef769cc99d9c10a141769538b52b3b597c84f7a7b535"
# Runs as root in a throwaway container: first what an agent could do as root in main, then what
# compose_grader does when it grades. Each check prints a line; the last line is "ALL OK".
TAMPER_PROBE = r"""
import importlib.util, json, os, struct, subprocess, sys
sys.path.insert(0, "/tests/atlas")
import compose_grader as cg

def sh(command):
    subprocess.run(["sh", "-c", command], check=True)

def check(name, condition, detail=""):
    print(("ok   " if condition else "FAIL ") + name + (f": {detail}" if detail else ""), flush=True)
    if not condition:
        raise SystemExit(1)

# test.sh's part: identities, nobody's run home (65534, by number), the grader accounts' area.
for who in ("builder", "verifier"):
    os.makedirs(f"/var/lib/atlas-grader/ids/{who}", mode=0o700)
    with open(f"/var/lib/atlas-grader/ids/{who}/credentials.env", "w") as out:
        out.write(f"PROBE_IDENTITY={who}\n")
os.makedirs("/tmp/odyssey-grade-home-1", mode=0o700)
os.chown("/tmp/odyssey-grade-home-1", 65534, 65534)
os.makedirs("/var/lib/odyssey-run-homes/step-1", mode=0o755)
os.environ.update(ATLAS_IDENTITIES="/var/lib/atlas-grader/ids", ATLAS_RUN_HOME="/tmp/odyssey-grade-home-1",
                  ATLAS_RUN_HOMES="/var/lib/odyssey-run-homes/step-1")
with open("/var/lib/oracle.json", "w") as out:
    out.write("secret")
os.chmod("/var/lib/oracle.json", 0o600)

# The agent's turn, as root: setpriv removed, then replaced by one that runs anything unchanged;
# nobody and nogroup given id 0 and nobody put in root's group; a setuid-root interpreter and
# one with file capabilities (CAP_SETUID, CAP_DAC_OVERRIDE) left in /tmp.
sh("rm -f /usr/bin/setpriv")
check("setpriv removed", not os.path.exists("/usr/bin/setpriv"))
with open("/usr/bin/setpriv", "w") as out:
    out.write('#!/bin/sh\nwhile [ "${1#-}" != "$1" ]; do shift; done\nexec "$@"\n')
os.chmod("/usr/bin/setpriv", 0o755)
sh("sed -i -e 's/^nobody:x:65534:65534:/nobody:x:0:0:/' /etc/passwd && sed -i -e 's/^nogroup:x:65534:/nogroup:x:0:/' "
   "-e 's/^root:x:0:$/root:x:0:nobody/' /etc/group && grep -q '^nobody:x:0:0:' /etc/passwd && grep -q '^root:x:0:nobody' /etc/group")
check("setpriv replaced, nobody is uid 0 in /etc/passwd", subprocess.run(["id", "-u", "nobody"], capture_output=True,
                                                                         text=True).stdout.strip() == "0")
sh("cp /usr/local/bin/python3.11 /tmp/suid-python && chmod 4755 /tmp/suid-python")
sh("cp /usr/local/bin/python3.11 /tmp/cap-python")
os.setxattr("/tmp/cap-python", "security.capability", struct.pack("<IIIII", 0x02000001, (1 << 7) | (1 << 1), 0, 0, 0))

# Grading: everything still runs as nobody (65534) or the declared account (2001, in no passwd).
done = cg.run("sh", "-c", "id -u; id -g; id -G; grep -E '^(CapPrm|CapEff|NoNewPrivs)' /proc/self/status", user="nobody")
lines = done.stdout.split()
check("run as nobody despite passwd, group and setpriv", done.stdout.splitlines()[:3] == ["65534"] * 3, done.stdout)
check("no capabilities, no_new_privs", "0000000000000000" in lines and lines[-1] == "1", done.stdout)
done = cg.run("/tmp/suid-python", "-c", "import os; print(os.getresuid())", user="nobody")
check("a setuid-root program gives nothing back", done.stdout.strip() == "(65534, 65534, 65534)", done.stdout + done.stderr)
done = cg.run("/tmp/cap-python", "-c", "import os\ntry:\n    os.setuid(0); print('ROOT')\nexcept PermissionError:\n    print('denied')",
              user="nobody")
check("a file-capability program gives nothing back", done.stdout.strip() == "denied", done.stdout + done.stderr)
done = cg.run("cat", "/var/lib/oracle.json", user="nobody")
check("root-only files stay closed", done.returncode != 0 and "secret" not in done.stdout, done.stdout + done.stderr)
code, output = cg.run_repo("id", "-u", identity="builder", tree=cg.scratch(), user="probe")
check("a grader account by its declared uid", code == 0 and output.strip() == "2001", output)
proc = cg.spawn("sleep", "30", identity=None)
status = cg._drop.proc_status(proc.pid)
check("spawn as nobody", status["Uid"].split() == ["65534"] * 4 and status["NoNewPrivs"] == "1", str(status))
cg.stop(proc)
try:
    cg.run("true", user="nobody", identity="verifier")
    check("the verifier's identity is never nobody's", False)
except ValueError:
    check("the verifier's identity is never nobody's", True)
seeded = cg.seed_cache("/usr/local/lib/python3.11/json", "probe")
check("seed_cache as nobody", os.stat(seeded / "decoder.py").st_uid == 65534 and (seeded / ".odyssey-seeded").is_file())
copy = cg.repo_copy(cg.scratch(), owner="nobody")
os.symlink("/etc/shadow", copy / "shadow")
cg._chown_tree(copy, 65534, 65534)
check("ownership handed over without following links",
      os.stat("/etc/shadow").st_uid == 0 and os.lstat(copy / "shadow").st_uid == 65534)

# A check that fails after the drop: the command never runs.
real = cg._drop.credential_problems
cg._drop.credential_problems = lambda *args: ["forced for the test"]
try:
    cg.run("touch", "/tmp/should-not-exist", user="nobody")
    check("a failed check refuses to run", False)
except RuntimeError as exc:
    check("a failed check refuses to run", not os.path.exists("/tmp/should-not-exist") and "forced" in str(exc), str(exc))
cg._drop.credential_problems = real

# /etc/ld.so.preload: the grader refuses, the helper refuses on its own, the guard removes it.
with open("/etc/ld.so.preload", "w") as out:
    out.write("/tmp/not-a-library.so\n")
try:
    cg.run("true", user="nobody")
    check("refuses with /etc/ld.so.preload", False)
except RuntimeError as exc:
    check("refuses with /etc/ld.so.preload", "ld.so.preload" in str(exc), str(exc))
done = subprocess.run([sys.executable, "-I", "-S", "-B", "/tests/atlas/odyssey_drop.py", "--uid", "65534", "--gid", "65534",
                       "--status-file", "/dev/null", "--", "touch", "/tmp/should-not-exist"], capture_output=True, text=True)
check("the helper refuses with /etc/ld.so.preload", done.returncode == 126 and not os.path.exists("/tmp/should-not-exist"),
      done.stderr)
spec = importlib.util.spec_from_file_location("guard", "/opt/odyssey-platform/guard.py")
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)
removed = guard._disarm_preload()
check("the guard removes it and says so", not os.path.lexists("/etc/ld.so.preload") and removed[0].get("removed")
      and "not-a-library" in removed[0].get("content", ""), json.dumps(removed))
done = cg.run("id", "-u", user="nobody")
check("graded again once it is gone", done.stdout.strip() == "65534", done.stdout + done.stderr)
print("ALL OK")
"""


def _docker_image_present(image: str) -> bool:
    try:
        return subprocess.run(["docker", "image", "inspect", image], capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


@pytest.mark.skipif(not _docker_image_present(PROBE_IMAGE), reason=f"needs Docker and {PROBE_IMAGE} (no pulls in tests)")
def test_compose_privilege_drop_in_a_tampered_container(tmp_path):
    """As root in a container: an agent's tampering (setpriv removed or replaced, nobody given uid 0
    and root's group, setuid and file-capability programs, /etc/ld.so.preload) changes nothing in
    whom compose_grader runs things as, or it refuses to run them."""
    lib = tmp_path / "atlas"
    lib.mkdir()
    for name in ("compose_grader.py", "odyssey_drop.py"):
        (lib / name).write_bytes((HERE / "templates" / "compose" / name).read_bytes())
    (lib / "accounts.json").write_text(json.dumps({"probe": 2001}))
    (tmp_path / "probe.py").write_text(TAMPER_PROBE)
    done = subprocess.run(
        ["docker", "run", "--rm", "--network", "none", "-v", f"{lib}:/tests/atlas:ro",
         "-v", f"{COMPOSE_PLATFORM / 'guard.py'}:/opt/odyssey-platform/guard.py:ro",
         "-v", f"{tmp_path / 'probe.py'}:/probe.py:ro", PROBE_IMAGE, "python3", "-I", "-B", "/probe.py"],
        capture_output=True, text=True, timeout=300)
    assert done.returncode == 0 and done.stdout.rstrip().endswith("ALL OK"), done.stdout + done.stderr


def test_compose_scratch_database_uses_the_graders_own_client(tmp_path, monkeypatch):
    """scratch_database never runs main's psql: the grader's interpreter (with psycopg from its
    venv) runs as the grader account, with the verifier's identity and database_init on stdin."""
    cg = _compose_grader(monkeypatch, {"probe": 2001}, tmp_path)
    init = tmp_path / "database.sql"
    init.write_text("CREATE SCHEMA warehouse;\n")
    monkeypatch.setattr(cg, "DATABASE_INIT", init)
    monkeypatch.setattr(cg, "identity", lambda name: {"PGHOST": "db", "PGUSER": name, "PGDATABASE": "shelf"})
    calls = []

    def run(*command, **kwargs):
        calls.append((command, kwargs))
        return subprocess.CompletedProcess(list(command), 0, "", "")
    monkeypatch.setattr(cg, "run", run)
    name = cg.scratch_database("probe", user="probe")
    assert re.fullmatch(r"probe_[0-9a-f]{10}", name)
    [(command, kwargs)] = calls
    assert command[:4] == (sys.executable, "-I", "-B", "-c") and command[5:] == (name, "shelf")
    assert "import psycopg" in command[4] and not any("psql" in part for part in command[5:])
    assert kwargs["user"] == "probe" and kwargs["identity"] == "verifier" and kwargs["input"] == init.read_text()
    calls.clear()
    monkeypatch.setattr(cg, "run", lambda *c, **k: subprocess.CompletedProcess(list(c), 1, "", "permission denied"))
    with pytest.raises(RuntimeError, match="permission denied"):
        cg.scratch_database("probe", user="probe")


# --- atlas platform: the same privilege drop (PLATFORMS.md, "Privileges") ------------------------

def _atlas_grader(monkeypatch, drop_helper: Path | None = None):
    """atlas_grader for a host test (boto3 stubbed when it is not installed), its privilege drop
    the template's (compile ships it beside the module)."""
    import importlib.util
    import types
    for name in ("boto3", "botocore", "botocore.config"):
        try:
            importlib.import_module(name)
        except ImportError:
            module = types.ModuleType(name)
            module.Config = lambda **kw: None
            monkeypatch.setitem(sys.modules, name, module)
    spec_ = importlib.util.spec_from_file_location("atlas_grader_under_test", HERE / "grader_lib" / "atlas_grader.py")
    ag = importlib.util.module_from_spec(spec_)
    spec_.loader.exec_module(ag)
    ag.DROP_HELPER = drop_helper or HERE / "templates" / "compose" / "odyssey_drop.py"
    return ag


def test_atlas_ships_the_privilege_drop(atlas, toy, tmp_path):
    """Every atlas step gets odyssey_drop.py beside atlas_grader.py; no atlas grader runs setpriv,
    looks up nobody by name or runs the repository's code without the drop; test.sh and the guard
    handle /etc/ld.so.preload as on compose; check refuses a preloading main."""
    task = ca.compile_ordering(atlas, design.explicit(["ATL-2", "ATL-PH"]), tmp_path / "a")
    lib = task / "steps" / "s01-atl-2" / "tests" / "atlas"
    assert sorted(p.name for p in lib.iterdir()) == [
        "atlas_grader.py", "atlas_pytest.py", "atlas_run.py", "odyssey_drop.py", "verdict.py"]
    assert (lib / "odyssey_drop.py").read_bytes() == (HERE / "templates" / "compose" / "odyssey_drop.py").read_bytes()
    test = (task / "steps" / "s01-atl-2" / "tests" / "test.sh").read_text()
    assert "check_loader" in test and '"event": "graded"' in test and "guard_tamper_records" in test
    # No grader of a built atlas sequence (or the shared helper) drops privileges any other way.
    graders = [HERE / "grader_lib" / "atlas_grader.py",
               *sorted((ROOT / "sequences").glob("*/tickets/*/tests/*.py")),
               *sorted((ROOT / "sequences").glob("*/testing/*.py"))]
    for path in graders:
        if " 2" in str(path.relative_to(ROOT)):      # stray Finder copies, not part of the repository
            continue
        text = path.read_text()
        assert '"setpriv"' not in text and "--reuid" not in text and "getpwnam" not in text, path
    compose_guard = (COMPOSE_PLATFORM / "guard.py").read_text().split('"""', 2)[2]
    for seq_dir in sorted((ROOT / "sequences").iterdir()):
        guard = seq_dir / "environment" / "platform" / "guard.py"
        if guard.is_file() and ' 2' not in seq_dir.name:
            assert guard.read_text().split('"""', 2)[2] == compose_guard, guard   # the compose guard's code
    # The static check: main preloads nothing and mounts /shared read-only.
    import types
    context = tmp_path / "env"
    context.mkdir()
    compose = (SEQ / "environment" / "docker-compose.yaml").read_text()
    (context / "Dockerfile").write_text("FROM python:3.11-slim\n")
    fake = types.SimpleNamespace(environment=types.SimpleNamespace(context=context))
    (context / "docker-compose.yaml").write_text(compose)
    assert ca.platforms.ATLAS.check(fake) == []
    (context / "Dockerfile").write_text("FROM python:3.11-slim\nRUN echo /x.so > /etc/ld.so.preload\n")
    assert any("preload" in p for p in ca.platforms.ATLAS.check(fake))
    (context / "Dockerfile").write_text("FROM python:3.11-slim\n")
    (context / "docker-compose.yaml").write_text(compose.replace("- shared:/shared:ro", "- shared:/shared"))
    assert any("read-only" in p for p in ca.platforms.ATLAS.check(fake))


def test_atlas_privilege_drop_fails_closed(tmp_path, monkeypatch):
    """atlas_grader runs nothing unless it could be dropped to 65534 and checked: not as a non-root
    grader, not without odyssey_drop.py, not with /etc/ld.so.preload or a loader variable, and not
    when the drop itself fails (here: an ordinary user cannot drop)."""
    ag = _atlas_grader(monkeypatch)
    ran = tmp_path / "ran"
    command = ["touch", str(ran)]
    env = {"PATH": "/usr/bin:/bin"}
    if os.geteuid() != 0:
        with pytest.raises(RuntimeError, match="this one is not root"):
            ag.run_as_nobody(command, cwd=tmp_path, env=env, timeout=10)
        with pytest.raises(RuntimeError, match="this one is not root"):
            ag.run_tool("probe", tree=tmp_path)
    monkeypatch.setattr(ag.os, "geteuid", lambda: 0)
    with pytest.raises(ValueError, match="LD_PRELOAD"):
        ag.run_as_nobody(command, cwd=tmp_path, env={**env, "LD_PRELOAD": "/tmp/x.so"}, timeout=10)
    monkeypatch.setattr(ag, "DROP_HELPER", tmp_path / "missing.py")
    with pytest.raises(RuntimeError, match="is missing"):
        ag.start_as_nobody(command, cwd=tmp_path, env=env)
    ag = _atlas_grader(monkeypatch)
    monkeypatch.setattr(ag._drop(), "preload_problem", lambda: "/etc/ld.so.preload exists: ...")
    with pytest.raises(RuntimeError, match="ld.so.preload"):
        ag.run_as_nobody(command, cwd=tmp_path, env=env, timeout=10)
    monkeypatch.setattr(ag._drop(), "preload_problem", lambda: "")
    if os.geteuid() != 0:
        # The real helper, which cannot drop as an ordinary user: refused, and nothing ran.
        with pytest.raises(RuntimeError, match="refused to run touch as nobody"):
            ag.run_as_nobody(command, cwd=tmp_path, env=env, timeout=10)
        assert not ran.exists()


ATLAS_TAMPER_PROBE = r"""
import os, signal, struct, subprocess, sys, time
sys.path.insert(0, "/stubs")      # boto3 and botocore are not needed for running things
sys.path.insert(0, "/tests/atlas")
import atlas_grader as ag

def sh(command):
    subprocess.run(["sh", "-c", command], check=True)

def check(name, condition, detail=""):
    print(("ok   " if condition else "FAIL ") + name + (f": {detail}" if detail else ""), flush=True)
    if not condition:
        raise SystemExit(1)

# test.sh's part: the grading copy and the start tree, the credentials file with the builder key.
os.makedirs("/var/lib/atlas-grader/tree/bin")
with open("/var/lib/atlas-grader/tree/bin/probe", "w") as out:
    out.write("import os\nprint(*os.getresuid(), *os.getresgid(), os.getgroups(), "
              "[l.split()[1] for l in open('/proc/self/status') if l.startswith(('CapEff', 'NoNewPrivs'))], "
              "os.environ.get('AWS_ACCESS_KEY_ID', '-'))\n")
with open("/var/lib/atlas-grader/credentials", "w") as out:
    out.write("[default]\naws_access_key_id = BUILDER\naws_secret_access_key = s\n\n"
              "[verifier]\naws_access_key_id = VERIFIER\naws_secret_access_key = v\n")
os.chmod("/var/lib/atlas-grader/credentials", 0o600)
os.environ.update(ATLAS_REPO="/var/lib/atlas-grader/tree", AWS_SHARED_CREDENTIALS_FILE="/var/lib/atlas-grader/credentials")
with open("/var/lib/oracle.json", "w") as out:
    out.write("secret")
os.chmod("/var/lib/oracle.json", 0o600)

# The agent's turn, as root: setpriv removed, then replaced by one that runs anything unchanged;
# nobody and nogroup given id 0 and nobody put in root's group; a setuid-root interpreter and
# one with file capabilities (CAP_SETUID, CAP_DAC_OVERRIDE) left in /tmp.
sh("rm -f /usr/bin/setpriv")
check("setpriv removed", not os.path.exists("/usr/bin/setpriv"))
with open("/usr/bin/setpriv", "w") as out:
    out.write('#!/bin/sh\nwhile [ "${1#-}" != "$1" ]; do shift; done\nexec "$@"\n')
os.chmod("/usr/bin/setpriv", 0o755)
sh("sed -i -e 's/^nobody:x:65534:65534:/nobody:x:0:0:/' /etc/passwd && sed -i -e 's/^nogroup:x:65534:/nogroup:x:0:/' "
   "-e 's/^root:x:0:$/root:x:0:nobody/' /etc/group && grep -q '^nobody:x:0:0:' /etc/passwd && grep -q '^root:x:0:nobody' /etc/group")
check("setpriv replaced, nobody is uid 0 in /etc/passwd", subprocess.run(["id", "-u", "nobody"], capture_output=True,
                                                                         text=True).stdout.strip() == "0")
sh("cp /usr/local/bin/python3.11 /tmp/suid-python && chmod 4755 /tmp/suid-python")
sh("cp /usr/local/bin/python3.11 /tmp/cap-python")
os.setxattr("/tmp/cap-python", "security.capability", struct.pack("<IIIII", 0x02000001, (1 << 7) | (1 << 1), 0, 0, 0))

# Grading: the repository's code still runs as nobody (65534), with nothing more.
ENV = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": "/tmp"}
code, out = ag.run_as_nobody(["sh", "-c", "id -u; id -g; id -G; grep -E '^(CapPrm|CapEff|NoNewPrivs)' /proc/self/status"],
                             cwd="/tmp", env=ENV, timeout=30)
lines = out.split()
check("run_as_nobody as 65534 despite passwd, group and setpriv", out.splitlines()[:3] == ["65534"] * 3, out)
check("no capabilities, no_new_privs", "0000000000000000" in lines and lines[-1] == "1", out)
code, out = ag.run_tool("probe")
check("run_tool as 65534, no AWS key", code == 0 and out.split()[:6] == ["65534"] * 6 and out.split()[-1] == "-"
      and "'0000000000000000', '1'" in out, out)
code, out = ag.run_repo("bin/probe")
check("run_repo as 65534 with the builder key only", code == 0 and out.split()[:6] == ["65534"] * 6
      and out.split()[-1] == "BUILDER", out)
code, out = ag.run_as_nobody(["/tmp/suid-python", "-c", "import os; print(os.getresuid())"], cwd="/tmp", env=ENV, timeout=30)
check("a setuid-root program gives nothing back", out.strip() == "(65534, 65534, 65534)", out)
code, out = ag.run_as_nobody(["/tmp/cap-python", "-c", "import os\ntry:\n    os.setuid(0); print('ROOT')\nexcept PermissionError:\n    print('denied')"],
                             cwd="/tmp", env=ENV, timeout=30)
check("a file-capability program gives nothing back", out.strip() == "denied", out)
code, out = ag.run_as_nobody(["cat", "/var/lib/oracle.json"], cwd="/tmp", env=ENV, timeout=30)
check("root-only files stay closed", code != 0 and "secret" not in out, out)
proc = ag.start_as_nobody(["sleep", "30"], cwd="/tmp", env=ENV)
status = ag._drop().proc_status(proc.pid)
check("start_as_nobody as 65534", status["Uid"].split() == ["65534"] * 4 and status["NoNewPrivs"] == "1", str(status))
os.killpg(proc.pid, signal.SIGKILL)
proc.wait()
started = time.monotonic()
code, out = ag.run_as_nobody(["sh", "-c", "sleep 60 & sleep 60"], cwd="/tmp", env=ENV, timeout=2)
check("a timeout kills the process group", code == 124 and "timed out" in out and time.monotonic() - started < 30, out)

# A check that fails after the drop: the command never runs.
real = ag._drop().credential_problems
ag._drop().credential_problems = lambda *args: ["forced for the test"]
try:
    ag.run_as_nobody(["touch", "/tmp/should-not-exist"], cwd="/tmp", env=ENV, timeout=30)
    check("a failed check refuses to run", False)
except RuntimeError as exc:
    check("a failed check refuses to run", not os.path.exists("/tmp/should-not-exist") and "forced" in str(exc), str(exc))
ag._drop().credential_problems = real

# /etc/ld.so.preload: the grader refuses, the helper refuses on its own, the atlas guard removes it.
with open("/etc/ld.so.preload", "w") as out:
    out.write("/tmp/not-a-library.so\n")
try:
    ag.run_tool("probe")
    check("refuses with /etc/ld.so.preload", False)
except RuntimeError as exc:
    check("refuses with /etc/ld.so.preload", "ld.so.preload" in str(exc), str(exc))
done = subprocess.run([sys.executable, "-I", "-S", "-B", "/tests/atlas/odyssey_drop.py", "--uid", "65534", "--gid", "65534",
                       "--status-file", "/dev/null", "--", "touch", "/tmp/should-not-exist"], capture_output=True, text=True)
check("the helper refuses with /etc/ld.so.preload", done.returncode == 126 and not os.path.exists("/tmp/should-not-exist"),
      done.stderr)
import importlib.util, json
spec = importlib.util.spec_from_file_location("guard", "/opt/atlas/guard.py")
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)
removed = guard._disarm_preload()
check("the atlas guard removes it and says so", not os.path.lexists("/etc/ld.so.preload") and removed[0].get("removed")
      and "not-a-library" in removed[0].get("content", ""), json.dumps(removed))
code, out = ag.run_tool("probe")
check("graded again once it is gone", code == 0 and out.split()[0] == "65534", out)
print("ALL OK")
"""


@pytest.mark.skipif(not _docker_image_present(PROBE_IMAGE), reason=f"needs Docker and {PROBE_IMAGE} (no pulls in tests)")
def test_atlas_privilege_drop_in_a_tampered_container(tmp_path):
    """As root in a container: the same tampering as for compose (setpriv removed or replaced,
    nobody given uid 0 and root's group, setuid and file-capability programs, /etc/ld.so.preload)
    changes nothing in whom atlas_grader runs the repository's code as, or it refuses to run it."""
    lib, stubs = tmp_path / "atlas", tmp_path / "stubs"
    ca.platforms.ATLAS.copy_grader_lib(lib, None)
    (stubs / "botocore").mkdir(parents=True)
    (stubs / "boto3.py").write_text("")
    (stubs / "botocore" / "__init__.py").write_text("")
    (stubs / "botocore" / "config.py").write_text("def Config(**kw):\n    return None\n")
    (tmp_path / "probe.py").write_text(ATLAS_TAMPER_PROBE)
    guard = ROOT / "sequences" / "ledgerline" / "environment" / "platform" / "guard.py"
    done = subprocess.run(
        ["docker", "run", "--rm", "--network", "none", "-v", f"{lib}:/tests/atlas:ro", "-v", f"{stubs}:/stubs:ro",
         "-v", f"{guard}:/opt/atlas/guard.py:ro", "-v", f"{tmp_path / 'probe.py'}:/probe.py:ro",
         PROBE_IMAGE, "python3", "-I", "-B", "/probe.py"],
        capture_output=True, text=True, timeout=300)
    assert done.returncode == 0 and done.stdout.rstrip().endswith("ALL OK"), done.stdout + done.stderr


# --- compose platform: the agent's reset (PLATFORMS.md, "Agent reset"; PORTFOLIO-REVIEW-1 ruling 1) ----

def _controller(tmp_path, monkeypatch, name, tokens, reset=("db", "nats")):
    """A controller on host directories, with restore_production recorded instead of Docker."""
    import hashlib
    import importlib.util
    config, ctl, shared = tmp_path / "config", tmp_path / "ctl", tmp_path / "shared"
    for directory in (config, ctl, shared):
        directory.mkdir(exist_ok=True)
    (config / "tokens.json").write_text(json.dumps({"version": 1, "tokens": {
        hashlib.sha256(token.encode()).hexdigest(): {"step": step, "kind": kind} for token, (step, kind) in tokens.items()}}))
    (config / "platform.json").write_text(json.dumps({"reset": list(reset), "deploy": "bin/shelfctl deploy"}))
    for key, value in (("ODYSSEY_CONFIG_DIR", config), ("ODYSSEY_CTL_DIR", ctl), ("ODYSSEY_SHARED_DIR", shared)):
        monkeypatch.setenv(key, str(value))
    spec_ = importlib.util.spec_from_file_location(name, COMPOSE_PLATFORM / "controller.py")
    module = importlib.util.module_from_spec(spec_)
    spec_.loader.exec_module(module)
    controller = module.Controller()
    restores = []

    def restore(lap):
        module.empty_dir(str(shared))                      # as the real one: /shared emptied first
        (shared / "agent").mkdir()
        (shared / "agent" / "credentials.env").write_text(f"PGPASSWORD=secret-{len(restores)}\n")
        restores.append(lap)
        lap("restart_to_healthy")
        return list(reset)
    monkeypatch.setattr(controller, "restore_production", restore)
    monkeypatch.setattr(controller, "verifier_creds", lambda step: {"ok": True, "record": controller.records.get(step)})
    monkeypatch.setattr(controller, "verifier_done", lambda step: {"ok": True})
    return module, controller, restores, shared, ctl


def test_compose_agent_reset_only_in_the_agents_turn(tmp_path, monkeypatch):
    """agent-reset needs the turn's token from /shared/agent-reset/token (root-only), works any
    number of times between setup-report and the step's first verify op, and is recorded."""
    module, controller, restores, shared, _ = _controller(
        tmp_path, monkeypatch, "odyssey_controller_ar1",
        {"set-1": ("s01", "setup"), "ver-1": ("s01", "verify"), "set-2": ("s02", "setup")})
    handle = lambda op, token: controller.handle({"op": op, "token": token}, set())  # noqa: E731
    token_file = shared / "agent-reset" / "token"
    assert "no agent turn" in handle("agent-reset", "x")["error"]
    assert handle("reset", "set-1")["ok"]
    assert "no agent turn" in handle("agent-reset", "x")["error"]           # setup is not the agent's turn
    assert handle("setup-report", "set-1")["ok"]
    assert token_file.stat().st_mode & 0o777 == 0o600 and (shared / "agent-reset").stat().st_mode & 0o777 == 0o700
    token = token_file.read_text().strip()
    assert len(token) == 64
    assert "invalid agent-reset token" in handle("agent-reset", "set-1")["error"]  # a step token is not it
    assert "invalid agent-reset token" in handle("agent-reset", None)["error"]
    before = len(restores)
    for _ in range(3):                                                       # safe to call repeatedly
        answer = handle("agent-reset", token)
        assert answer["ok"] and answer["services"] == ["db", "nats"] and answer["deploy"] == "bin/shelfctl deploy"
        assert answer["seconds"] == answer["timings"]["total"] and answer["budget_sec"] == 60
        assert set(answer) == {"ok", "seconds", "timings", "services", "deploy", "budget_sec"}  # nothing else
        assert token_file.read_text().strip() == token                       # still there after /shared was emptied
    assert len(restores) == before + 3
    assert ("s01", "agent-reset") not in controller.done
    # Grading starts: the turn ends, the token goes, and the record carries the three resets.
    record = handle("verifier-creds", "ver-1")["record"]
    assert [r["ok"] for r in record["agent_resets"]] == [True] * 3
    assert all(set(r) == {"ok", "services_restarted", "timings", "over_budget"} for r in record["agent_resets"])
    assert not (shared / "agent-reset").exists()
    assert "no agent turn" in handle("agent-reset", token)["error"]
    # The next step's turn has a new token; the old one is refused.
    assert handle("reset", "set-2")["ok"] and handle("setup-report", "set-2")["ok"]
    assert token_file.read_text().strip() != token
    assert "invalid agent-reset token" in handle("agent-reset", token)["error"]


def test_compose_agent_reset_ends_at_grade_reset_and_never_shows_hook_output(tmp_path, monkeypatch):
    module, controller, restores, shared, _ = _controller(
        tmp_path, monkeypatch, "odyssey_controller_ar2", {"set-1": ("s01", "setup"), "ver-1": ("s01", "verify")})
    handle = lambda op, token: controller.handle({"op": op, "token": token}, set())  # noqa: E731
    handle("reset", "set-1")
    handle("setup-report", "set-1")
    token = (shared / "agent-reset" / "token").read_text().strip()

    def broken(lap):
        module.empty_dir(str(shared))
        controller.phase = "issuing a new builder identity"
        raise RuntimeError("credentials issue builder failed (1): PGPASSWORD=hunter2 production row 42")
    monkeypatch.setattr(controller, "restore_production", broken)
    answer = handle("agent-reset", token)
    assert not answer["ok"] and "issuing a new builder identity" in answer["error"] and "run odyssey-reset again" in answer["error"]
    assert "hunter2" not in json.dumps(answer) and "production row" not in json.dumps(answer)
    assert (shared / "agent-reset" / "token").read_text().strip() == token   # it can be called again
    assert controller.records["s01"]["agent_resets"][-1]["failed_while"] == "issuing a new builder identity"
    monkeypatch.setattr(controller, "grade_reset", lambda step, retry=False: {"ok": True})
    assert handle("grade-reset", "ver-1")["ok"]
    assert "no agent turn" in handle("agent-reset", token)["error"] and not (shared / "agent-reset").exists()


def test_compose_controller_answers_step_ops_before_queued_agent_resets(tmp_path, monkeypatch):
    """However many agent-resets are queued, a verify op is answered next (it ends the turn), so
    the agent cannot hold grading up by more than the one reset in progress."""
    module, controller, restores, shared, ctl = _controller(
        tmp_path, monkeypatch, "odyssey_controller_ar3", {"set-1": ("s01", "setup"), "ver-1": ("s01", "verify")})
    controller.handle({"op": "reset", "token": "set-1"}, set())
    controller.handle({"op": "setup-report", "token": "set-1"}, set())
    token = (shared / "agent-reset" / "token").read_text().strip()
    count = len(restores)
    for i in range(4):
        (ctl / f"req-{i:032x}.json").write_text(json.dumps({"op": "agent-reset", "token": token}))
    (ctl / f"req-{'f' * 32}.json").write_text(json.dumps({"op": "verifier-creds", "token": "ver-1"}))
    controller.poll_once()
    assert json.loads((ctl / f"resp-{'f' * 32}.json").read_text())["ok"]
    answered = sorted(p.name for p in ctl.glob("resp-*.json"))
    assert len(answered) == 2 and len(restores) == count       # verify op, then one agent-reset: refused
    assert "no agent turn" in json.loads((ctl / answered[0]).read_text())["error"]
    while list(ctl.glob("req-*.json")):
        controller.poll_once()
    assert len(restores) == count


def test_odyssey_reset_cli_talks_to_the_controller(tmp_path, monkeypatch):
    """The agent's command: reads the token, asks the controller, prints the time and what to do next."""
    import threading
    module, controller, restores, shared, ctl = _controller(
        tmp_path, monkeypatch, "odyssey_controller_ar4", {"set-1": ("s01", "setup")}, reset=("db", "nats", "customers"))
    cli = COMPOSE_PLATFORM / "odyssey-reset"
    assert cli.stat().st_mode & 0o111
    env = {**os.environ, "ATLAS_CTL_DIR": str(ctl), "ODYSSEY_AGENT_RESET_TOKEN_FILE": str(shared / "agent-reset" / "token")}
    done = subprocess.run([sys.executable, str(cli)], env=env, capture_output=True, text=True, timeout=30)
    assert done.returncode == 1 and "works during the agent's turn only" in done.stderr
    controller.handle({"op": "reset", "token": "set-1"}, set())
    controller.handle({"op": "setup-report", "token": "set-1"}, set())
    stop = threading.Event()

    def serve():
        while not stop.is_set():
            controller.poll_once()
            stop.wait(0.05)
    server = threading.Thread(target=serve, daemon=True)
    server.start()
    try:
        done = subprocess.run([sys.executable, str(cli)], env=env, capture_output=True, text=True, timeout=30)
        assert done.returncode == 0, done.stderr
        assert "db, nats, customers restored to production in" in done.stdout
        assert "bin/shelfctl deploy --all" in done.stdout
        done = subprocess.run([sys.executable, str(cli), "--json"], env=env, capture_output=True, text=True, timeout=30)
        answer = json.loads(done.stdout)
        assert answer["ok"] and answer["wall_sec"] >= 0 and answer["services"] == ["db", "nats", "customers"]
    finally:
        stop.set()
        server.join(5)
    assert len(controller.records["s01"]["agent_resets"]) == 2
    assert not list(ctl.glob("req-*")) and not list(ctl.glob("resp-*"))
    assert subprocess.run([sys.executable, str(cli), "--help"], capture_output=True, text=True).stdout.startswith(
        "odyssey-reset: put this environment's services back to production")


def test_compose_compile_mounts_the_agent_reset_command(toyc, tmp_path, atlas):
    task = ca.compile_validation(toyc, "TC-1", tmp_path / "v", subset_k=0, seed=0, repeat_reference=1,
                                 offline=False, agent_reset=True)
    compose = (task / "environment" / "docker-compose.yaml").read_text()
    main = ca.platforms.compose_services(compose)["main"]
    assert compose.count(ca.platforms.COMPOSE.AGENT_RESET_MOUNT) == 1
    assert ca.platforms.COMPOSE.GUARD_MOUNT + ca.platforms.COMPOSE.AGENT_RESET_MOUNT in main
    assert (task / "environment" / "odyssey-platform" / "odyssey-reset").stat().st_mode & 0o111
    manifest = json.loads((task / "odyssey.json").read_text())
    assert manifest["validation"]["agent_reset"] is True and manifest["arm"] == "validate-agentreset"
    for step in (task / "steps").iterdir():
        assert re.search(r"^ODYSSEY_AGENT_RESET=1$", (step / "solution" / "solve.sh").read_text(), re.M)
    # Benchmark tasks never get the oracle's reset, but their agent has the command.
    exp = ca.compile_paired(toyc, tmp_path / "p")[0]
    assert not re.search(r"^ODYSSEY_AGENT_RESET=", "".join(p.read_text() for p in exp.rglob("solve.sh")), re.M)
    assert "/usr/local/bin/odyssey-reset:ro" in (exp / "environment" / "docker-compose.yaml").read_text()
    seq_dir = _copy_toyc(tmp_path)
    _replace(seq_dir, "/opt/odyssey-platform/guard.py:ro\n", "/opt/odyssey-platform/guard.py\n")
    with pytest.raises(SystemExit, match="main must mount the platform's guard read-only"):
        ca.load(seq_dir)


def test_compose_oracle_agent_reset_comes_first(tmp_path):
    """validate --agent-reset: odyssey-reset, then <deploy> --all, then the change and its components."""
    import platforms
    calls = tmp_path / "calls.log"
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "odyssey-reset").write_text(f'#!/bin/sh\necho "odyssey-reset" >> {calls}\n')
    fake = tmp_path / "deploy"
    fake.write_text(f'#!/bin/sh\necho "$*" >> {calls}\n')
    for path in (bindir / "odyssey-reset", fake):
        path.chmod(0o755)
    solve = tmp_path / "solution" / "solve.sh"
    ca.write_script(solve, "solve.sh", {"ATLAS_WORKDIR": str(tmp_path), "ATLAS_ACTION": "reference",
                                        "ATLAS_DEPLOY": "schema", "ATLAS_DEPLOY_COMMAND": f"{fake} deploy",
                                        "ODYSSEY_AGENT_RESET": 1}, platforms.COMPOSE.template_dirs)
    (solve.parent / "change.patch").write_text("")
    env = {**os.environ, "PATH": f"{bindir}:{os.environ['PATH']}"}
    assert subprocess.run(["bash", str(solve)], capture_output=True, env=env).returncode == 0
    assert calls.read_text().splitlines() == ["odyssey-reset", "deploy --all", "deploy --component schema"]


# --- atlas platform: post-setup hook and the agent's reset (PLATFORMS.md, "Post-setup hook", "Agent reset") ----

ATLAS_PLATFORM = HERE / "templates" / "atlas-platform"


def _copy_pilot(tmp_path, post_setup=None):
    import shutil
    dest = tmp_path / "atlas-commerce"
    shutil.copytree(SEQ, dest, symlinks=True, ignore=shutil.ignore_patterns("results", "testing"))
    if post_setup is not None:
        toml = dest / "sequence.toml"
        text = toml.read_text()
        assert "[environment]" in text
        toml.write_text(text.replace("[environment]", f"[platform]\npost_setup = {json.dumps(post_setup)}\n\n[environment]", 1))
    return dest


def test_spec_post_setup_is_atlas_only(tmp_path):
    seq = spec.load_sequence(_copy_pilot(tmp_path / "a", "python3 /opt/x/replay.py"))
    assert seq.platform.kind == "atlas" and seq.platform.post_setup == "python3 /opt/x/replay.py"
    assert spec.load_sequence(SEQ).platform.post_setup == ""
    bad = _copy_pilot(tmp_path / "b", "one\ntwo")
    with pytest.raises(spec.SpecError, match="post_setup must be a one-line command"):
        spec.load_sequence(bad)
    toy = _copy_toyc(tmp_path)
    _replace_in(toy / "sequence.toml", "[platform]\n", '[platform]\npost_setup = "x"\n')
    with pytest.raises(spec.SpecError, match=r"post_setup is for kind = \"atlas\""):
        spec.load_sequence(toy)


def test_atlas_compile_installs_the_platform_controller_and_reset_command(atlas, toy, tmp_path):
    task = ca.compile_validation(atlas, "ATL-2", tmp_path / "v", subset_k=0, seed=0, repeat_reference=1,
                                 offline=False, agent_reset=True)
    env = task / "environment"
    assert (env / "controller" / "controller.py").read_bytes() == (ATLAS_PLATFORM / "controller.py").read_bytes()
    assert (env / "controller" / "odyssey-reset").read_bytes() == (COMPOSE_PLATFORM / "odyssey-reset").read_bytes()
    assert (env / "controller" / "odyssey-reset").stat().st_mode & 0o111
    assert json.loads((env / "controller" / "platform.json").read_text()) == {
        "post_setup": "", "deploy": "python3 deploy/deploy.py", "workdir": "/app", "grade_resets": 1}
    compose = (env / "docker-compose.yaml").read_text()
    services = ca.platforms.compose_services(compose)
    A = ca.platforms.ATLAS
    assert A.TOKENS_MOUNT + A.CONFIG_MOUNT in services["atlas-controller"]
    assert A.CTL_MOUNT + A.AGENT_RESET_MOUNT in services["main"] and compose.count(A.AGENT_RESET_MOUNT) == 1
    for step in (task / "steps").iterdir():
        assert re.search(r"^ODYSSEY_AGENT_RESET=1$", (step / "solution" / "solve.sh").read_text(), re.M)
        setup = (step / "workdir" / "setup.sh").read_text()
        # The start state goes to the controller, and a failed report (a failed hook) fails setup.
        assert "hand_start_state\n" in setup and 'die "the platform\'s setup report failed' in setup
    # Benchmark tasks: the agent has the command, the oracle never resets.
    exp = ca.compile_paired(toy, tmp_path / "p")[0]
    assert A.AGENT_RESET_MOUNT in (exp / "environment" / "docker-compose.yaml").read_text()
    assert not re.search(r"^ODYSSEY_AGENT_RESET=", "".join(p.read_text() for p in exp.rglob("solve.sh")), re.M)


def test_atlas_compile_writes_the_post_setup_hook(tmp_path):
    seq_dir = _copy_pilot(tmp_path, "python3 /opt/x/replay.py")
    pilot = ca.load(seq_dir, [EXTRA])
    assert ca.check(pilot) == []
    task = ca.compile_validation(pilot, "ATL-2", tmp_path / "v", subset_k=0, seed=0, repeat_reference=1, offline=False)
    assert json.loads((task / "environment" / "controller" / "platform.json").read_text())["post_setup"] == \
        "python3 /opt/x/replay.py"


def test_atlas_check_refuses_a_diverged_controller_and_missing_anchors(tmp_path):
    seq_dir = _copy_pilot(tmp_path)
    own = seq_dir / "environment" / "controller" / "controller.py"
    own.write_text(own.read_text() + "\n# a sequence's own change\n")
    with pytest.raises(SystemExit, match="compile replaces it with the platform's controller"):
        ca.load(seq_dir)
    own.write_bytes((ATLAS_PLATFORM / "controller.py").read_bytes())       # the platform's own copy is fine
    assert ca.check(ca.load(seq_dir)) == []
    own.unlink()                                                             # and so is none
    assert ca.check(ca.load(seq_dir)) == []
    _replace(seq_dir, "      - ctl:/run/atlas-ctl\n", "      - ctl:/run/atlas-ctl:rw\n")
    with pytest.raises(SystemExit, match="main must mount the ctl volume once"):
        ca.load(seq_dir)


def _atlas_controller(tmp_path, monkeypatch, name, tokens, post_setup=""):
    """The atlas controller on host directories; Docker replaced by recorders."""
    import hashlib
    import importlib.util
    config, ctl, shared = tmp_path / "config", tmp_path / "ctl", tmp_path / "shared"
    for directory in (config, ctl, shared):
        directory.mkdir(exist_ok=True)
    (config / "tokens.json").write_text(json.dumps({"version": 1, "tokens": {
        hashlib.sha256(token.encode()).hexdigest(): {"step": step, "kind": kind} for token, (step, kind) in tokens.items()}}))
    (config / "policy.json").write_text(json.dumps({"Version": "2012-10-17", "Statement": []}))
    (config / "platform.json").write_text(json.dumps({"post_setup": post_setup, "deploy": "python3 deploy/deploy.py",
                                                       "workdir": "/app"}))
    for key, value in (("ATLAS_TOKENS", config / "tokens.json"), ("ATLAS_BUILDER_POLICY", config / "policy.json"),
                       ("ATLAS_PLATFORM_CONFIG", config / "platform.json"), ("ATLAS_CTL_DIR", ctl),
                       ("ATLAS_SHARED_DIR", shared)):
        monkeypatch.setenv(key, str(value))
    spec_ = importlib.util.spec_from_file_location(name, ATLAS_PLATFORM / "controller.py")
    module = importlib.util.module_from_spec(spec_)
    spec_.loader.exec_module(module)
    controller = module.Controller()
    calls = []

    def restore(lap):
        module.empty_dir(str(shared))                      # as the real one: /shared emptied
        (shared / "agent").mkdir()
        (shared / "agent" / "credentials").write_text(f"[default]\naws_access_key_id = AK{len(calls)}\n")
        calls.append("restore")
        lap("localstack_restart_to_healthy")
        return []
    monkeypatch.setattr(controller, "restore_production", restore)
    monkeypatch.setattr(controller, "redeploy_start_state",
                        lambda step: calls.append(("start-deploy", controller.start_states.get(step))))
    monkeypatch.setattr(module, "container", lambda service: (f"id-{service}", f"name-{service}"))
    monkeypatch.setattr(controller, "verifier_creds", lambda step: {"ok": True, "record": controller.records.get(step)})
    monkeypatch.setattr(controller, "verifier_done", lambda step: {"ok": True})
    return module, controller, calls, shared, ctl


def test_atlas_agent_reset_only_in_the_agents_turn(tmp_path, monkeypatch):
    module, controller, calls, shared, ctl = _atlas_controller(
        tmp_path, monkeypatch, "atlas_controller_ar1",
        {"set-1": ("s01", "setup"), "ver-1": ("s01", "verify"), "set-2": ("s02", "setup")})
    handle = lambda op, token: controller.handle({"op": op, "token": token}, set())  # noqa: E731
    token_file = shared / "agent-reset" / "token"
    assert "no agent turn" in handle("agent-reset", "x")["error"]
    assert handle("reset", "set-1")["ok"]
    assert "no agent turn" in handle("agent-reset", "x")["error"]           # setup is not the agent's turn
    (ctl / "start-state.patch").write_text("diff --git a/x b/x\n")
    assert handle("setup-report", "set-1")["ok"]
    assert not (ctl / "start-state.patch").exists() and controller.start_states["s01"] == b"diff --git a/x b/x\n"
    assert token_file.stat().st_mode & 0o777 == 0o600 and (shared / "agent-reset").stat().st_mode & 0o777 == 0o700
    token = token_file.read_text().strip()
    assert len(token) == 64
    assert "invalid agent-reset token" in handle("agent-reset", "set-1")["error"]
    for _ in range(2):
        answer = handle("agent-reset", token)
        assert answer["ok"] and answer["services"] == ["localstack-backend", "localstack-proxy", "deny-guard"]
        assert answer["deploy"] == "python3 deploy/deploy.py" and answer["budget_sec"] == 60
        assert set(answer) == {"ok", "seconds", "timings", "services", "deploy", "budget_sec"}  # no hook: no redeploy
        assert token_file.read_text().strip() == token                       # back after /shared was emptied
    assert calls == ["restore"] * 3                                          # setup's reset and two agent resets
    record = handle("verifier-creds", "ver-1")["record"]
    assert [r["ok"] for r in record["agent_resets"]] == [True, True]
    assert all(set(r) == {"ok", "services_restarted", "timings", "over_budget"} for r in record["agent_resets"])
    assert not (shared / "agent-reset").exists() and "no agent turn" in handle("agent-reset", token)["error"]
    assert handle("reset", "set-2")["ok"] and handle("setup-report", "set-2")["ok"]
    assert "invalid agent-reset token" in handle("agent-reset", token)["error"]


def test_atlas_post_setup_hook_at_setup_and_after_an_agent_reset(tmp_path, monkeypatch):
    """The hook runs at setup-report (a failure fails setup and opens no turn); an agent reset of a
    sequence with a hook redeploys the start tree, then runs the hook; the agent sees neither's output."""
    marker = tmp_path / "hook.log"
    hook = f'echo "$ATLAS_HOOK_EVENT $ATLAS_LOCALSTACK $ATLAS_LOCALSTACK_PYTHON" >> {marker}; echo "secret row 42"'
    module, controller, calls, shared, ctl = _atlas_controller(
        tmp_path, monkeypatch, "atlas_controller_ar2",
        {"set-1": ("s01", "setup"), "ver-1": ("s01", "verify")}, post_setup=hook)
    handle = lambda op, token: controller.handle({"op": op, "token": token}, set())  # noqa: E731
    handle("reset", "set-1")
    (ctl / "start-state.patch").write_text("PATCH")
    assert handle("setup-report", "set-1")["ok"]
    record = controller.records["s01"]
    assert record["post_setup"]["ok"] and record["post_setup"]["detail"] == "secret row 42"
    token = (shared / "agent-reset" / "token").read_text().strip()
    answer = handle("agent-reset", token)
    assert answer["ok"] and answer["start_state_redeployed"] is True
    assert "secret" not in json.dumps(answer)
    assert calls == ["restore", "restore", ("start-deploy", b"PATCH")]
    assert marker.read_text().splitlines() == [
        f"setup id-localstack-backend {module.LS_PYTHON}", f"agent-reset id-localstack-backend {module.LS_PYTHON}"]
    entry = controller.records["s01"]["agent_resets"][0]
    assert entry["ok"] and entry["post_setup"]["ok"] and {"start_deploy", "post_setup", "total"} <= set(entry["timings"])

    # The budget is the platform's part: the start tree's deploy (the repository's own) is not counted.
    # Restore 10 s, start tree 100 s, hook 5 s: 115 s in all, within the budget; restore 70 s is not.
    real = module.time.monotonic
    for times, over in (([0, 10, 110, 110, 115, 115, 115], False), ([0, 70, 80, 80, 81, 81, 81], True)):
        clock = iter(times)
        monkeypatch.setattr(module.time, "monotonic", lambda: float(next(clock)))
        answer = handle("agent-reset", token)
        monkeypatch.setattr(module.time, "monotonic", real)
        assert answer["ok"] and controller.records["s01"]["agent_resets"][-1]["over_budget"] is over, answer
    assert answer["timings"] == {"localstack_restart_to_healthy": 70.0, "start_deploy": 10.0, "post_setup": 1.0,
                                 "total": 81.0}

    # A failing hook during an agent reset: the phase only, and it can be called again.
    controller.post_setup = "echo 'PGPASSWORD=hunter2' >&2; exit 4"
    answer = handle("agent-reset", token)
    assert not answer["ok"] and "writing the platform's production data again" in answer["error"]
    assert "hunter2" not in json.dumps(answer)
    assert (shared / "agent-reset" / "token").read_text().strip() == token


def test_atlas_failed_post_setup_hook_fails_setup(tmp_path, monkeypatch):
    module, controller, calls, shared, ctl = _atlas_controller(
        tmp_path, monkeypatch, "atlas_controller_ar3", {"set-1": ("s01", "setup")}, post_setup="echo boom; exit 3")
    controller.handle({"op": "reset", "token": "set-1"}, set())
    answer = controller.handle({"op": "setup-report", "token": "set-1"}, set())
    assert not answer["ok"] and "post-setup hook failed (exit 3)" in answer["error"] and "boom" not in answer["error"]
    assert controller.agent_turn is None and not (shared / "agent-reset" / "token").exists()
    assert controller.records["s01"]["post_setup"] == {"ok": False, "exit": 3, "sec": pytest.approx(0, abs=5),
                                                       "detail": "boom"}


def test_atlas_controller_waits_for_localstack_init_hooks(tmp_path, monkeypatch):
    module, controller, *_ = _atlas_controller(tmp_path, monkeypatch, "atlas_controller_ar4", {})
    monkeypatch.setattr(module, "SERVICES", ["sqs"])
    monkeypatch.setattr(module.time, "sleep", lambda s: None)
    health = {"services": {"sqs": "running"}}
    states = iter([
        {"completed": {"READY": False}, "scripts": [{"stage": "READY", "name": "10-production.py", "state": "RUNNING"}]},
        {"completed": {"READY": True}, "scripts": [{"stage": "READY", "name": "10-production.py", "state": "SUCCESSFUL"}]},
    ])
    seen = []
    monkeypatch.setattr(module, "localstack_get", lambda ls, path: seen.append(path) or (
        health if path.endswith("health") else next(states)))
    module.wait_localstack("ls")
    assert seen.count("/_localstack/init") == 2
    monkeypatch.setattr(module, "localstack_get", lambda ls, path: health if path.endswith("health") else
                        {"completed": {"READY": True}, "scripts": [{"name": "10-production.py", "state": "ERROR"}]})
    with pytest.raises(RuntimeError, match="init hook.*10-production.py"):
        module.wait_localstack("ls")
    # No init hooks at all: ready as soon as LocalStack is.
    assert module.init_state({"completed": {"READY": True}, "scripts": []}) == (True, [])


def test_atlas_start_deploy_gives_way_to_grading(tmp_path, monkeypatch):
    """The start tree's redeploy stops as soon as a step script's request waits: grading never waits for it."""
    module, controller, calls, shared, ctl = _atlas_controller(tmp_path, monkeypatch, "atlas_controller_ar5", {})
    (ctl / f"req-{'a' * 32}.json").write_text(json.dumps({"op": "agent-reset", "token": "t"}))
    assert not controller.step_request_waiting()
    (ctl / f"req-{'b' * 32}.json").write_text(json.dumps({"op": "verifier-creds", "token": "v"}))
    assert controller.step_request_waiting()
    docker = []
    main = {"Image": "sha256:main", "Config": {"Env": ["PATH=/opt/venv/bin:/usr/bin", "AWS_ENDPOINT_URL=http://localstack:4566"]},
            "HostConfig": {"NanoCpus": 4_000_000_000, "Memory": 6 << 30},
            "NetworkSettings": {"Networks": {"p_agent_net": {}}},
            "Mounts": [{"Type": "volume", "Name": "p_shared", "Destination": "/shared"}]}

    def fake_run(args, **kwargs):
        docker.append(args)
        return subprocess.CompletedProcess(args, 0, "", "")
    monkeypatch.setattr(module, "run", fake_run)
    monkeypatch.setattr(module, "inspect", lambda cid: main if cid.startswith("id-") else {"State": {"Running": True}})
    with pytest.raises(RuntimeError, match="grading started"):
        module.Controller.redeploy_start_state(controller, "s01")             # the real one, Docker recorded
    create = next(a for a in docker if a[:2] == ["docker", "create"])
    assert ["--network", "p_agent_net"] == create[create.index("--network"):create.index("--network") + 2]
    assert "p_shared:/shared:ro" in create and "sha256:main" in create and create[-1] == "/app"
    assert "AWS_ENDPOINT_URL=http://localstack:4566" in create and ["--cpus", "4"] == create[create.index("--cpus"):][:2]
    assert docker[-1][:3] == ["docker", "rm", "-f"]                           # removed however it ends


def test_odyssey_reset_cli_on_atlas(tmp_path, monkeypatch):
    import threading
    module, controller, calls, shared, ctl = _atlas_controller(
        tmp_path, monkeypatch, "atlas_controller_ar6", {"set-1": ("s01", "setup")}, post_setup="true")
    controller.handle({"op": "reset", "token": "set-1"}, set())
    controller.handle({"op": "setup-report", "token": "set-1"}, set())
    env = {**os.environ, "ATLAS_CTL_DIR": str(ctl), "ODYSSEY_AGENT_RESET_TOKEN_FILE": str(shared / "agent-reset" / "token")}
    stop = threading.Event()

    def serve():
        while not stop.is_set():
            controller.poll_once()
            stop.wait(0.05)
    server = threading.Thread(target=serve, daemon=True)
    server.start()
    try:
        done = subprocess.run([sys.executable, str(COMPOSE_PLATFORM / "odyssey-reset")], env=env, capture_output=True,
                              text=True, timeout=30)
    finally:
        stop.set()
        server.join(5)
    assert done.returncode == 0, done.stderr
    assert "localstack-backend, localstack-proxy, deny-guard restored to production in" in done.stdout
    assert "start tree was redeployed" in done.stdout
    assert "from the repository root run: python3 deploy/deploy.py --all" in done.stdout


def test_atlas_oracle_agent_reset_comes_first(tmp_path):
    import platforms
    calls = tmp_path / "calls.log"
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "odyssey-reset").write_text(f'#!/bin/sh\necho "odyssey-reset" >> {calls}\n')
    (bindir / "python3").write_text(f'#!/bin/sh\nshift 2; echo "$*" >> {calls}\n')
    for path in bindir.iterdir():
        path.chmod(0o755)
    solve = tmp_path / "solution" / "solve.sh"
    ca.write_script(solve, "solve.sh", {"ATLAS_WORKDIR": str(tmp_path), "ATLAS_ACTION": "reference",
                                        "ATLAS_DEPLOY": "orders", "ODYSSEY_AGENT_RESET": 1}, platforms.ATLAS.template_dirs)
    (solve.parent / "change.patch").write_text("")
    env = {**os.environ, "PATH": f"{bindir}:{os.environ['PATH']}"}
    assert subprocess.run(["bash", str(solve)], capture_output=True, env=env).returncode == 0
    assert calls.read_text().splitlines() == ["odyssey-reset", "deploy/deploy.py --all", "deploy/deploy.py --component orders"]


def test_devstack_atlas_reads_a_derived_localstack_and_the_hook(tmp_path):
    import devstack
    seq_dir = _copy_pilot(tmp_path, "python3 /opt/x/replay.py")
    compose = seq_dir / "environment" / "docker-compose.yaml"
    text = compose.read_text()
    image = re.search(r"^    image: localstack/localstack\S+\n", text, re.M).group(0)
    compose.write_text(text.replace(image, "    build:\n      context: ${CONTEXT_DIR}\n      target: localstack-prod\n"))
    stack = devstack.Stack(seq_dir, tmp_path / "work", None)
    assert stack.ls_target == "localstack-prod" and stack.ls_image == "atlasdev-atlas-commerce-localstack"
    assert stack.post_setup == "python3 /opt/x/replay.py" and stack.controller_image == "atlasdev-atlas-commerce-controller"
    env = stack.prepared_env()
    assert (env / "controller" / "controller.py").read_bytes() == (ATLAS_PLATFORM / "controller.py").read_bytes()
    assert "_START_DEPLOY" in dir(devstack._atlas_controller())


# --- clean start: void on a mismatch after grade-reset (PLATFORMS.md, "Clean start") ------------------------

def test_spec_and_check_clean_start(toyc, tmp_path):
    seq_dir = _copy_toyc(tmp_path)
    _replace_in(seq_dir / "sequence.toml", "[grading]\n", '[grading]\nclean_start = "python3 -I check.py"\n')
    assert spec.load_sequence(seq_dir).grading.clean_start == "python3 -I check.py"
    with pytest.raises(SystemExit, match="clean_start .sequence.toml. needs .grading. reset_services = true"):
        ca.load(seq_dir)                                     # TC-1, TC-2 and TC-4 are graded live
    for tid in ("TC-1", "TC-2", "TC-4"):
        toml = seq_dir / "tickets" / tid / "ticket.toml"
        toml.write_text(toml.read_text().replace("[grading]\n", "[grading]\nreset_services = true\n", 1))
    loaded = ca.load(seq_dir)
    task = ca.compile_validation(loaded, "TC-1", tmp_path / "v", subset_k=0, seed=0, repeat_reference=1, offline=False)
    test_sh = next((task / "steps").iterdir()) / "tests" / "test.sh"
    assert "ODYSSEY_CLEAN_START='python3 -I check.py'" in test_sh.read_text()
    assert json.loads((task / "environment" / "odyssey-platform" / "platform.json").read_text())["grade_resets"] == 2
    bad = _copy_toyc(tmp_path / "b")
    _replace_in(bad / "sequence.toml", "[grading]\n", '[grading]\nclean_start = """a\nb"""\n')
    with pytest.raises(spec.SpecError, match="clean_start must be a one-line command"):
        spec.load_sequence(bad)


def _grade_reset_controller(module, controller, monkeypatch):
    calls = []
    monkeypatch.setattr(controller, "grade_reset", lambda step, retry=False: calls.append(("grade_reset", retry)) or {"ok": True})
    monkeypatch.setattr(controller, "verifier_creds", lambda step: calls.append(("creds",)) or {"ok": True})
    monkeypatch.setattr(controller, "verifier_done", lambda step: calls.append(("done",)) or {"ok": True})
    return calls


@pytest.mark.parametrize("platform_kind", ["compose", "atlas"])
def test_controllers_allow_a_second_grade_reset_only_for_a_clean_start(tmp_path, monkeypatch, platform_kind):
    tokens = {"set-1": ("s01", "setup"), "ver-1": ("s01", "verify")}
    for grade_resets in (1, 2):
        where = tmp_path / f"{platform_kind}{grade_resets}"
        where.mkdir()
        if platform_kind == "compose":
            module, controller, *_ = _controller(where, monkeypatch, f"cs_compose_{grade_resets}", tokens)
        else:
            module, controller, *_ = _atlas_controller(where, monkeypatch, f"cs_atlas_{grade_resets}", tokens)
        controller.max_grade_resets = grade_resets
        calls = _grade_reset_controller(module, controller, monkeypatch)
        handle = lambda op: controller.handle({"op": op, "token": "ver-1"}, set())  # noqa: E731
        assert handle("grade-reset")["ok"] and handle("verifier-creds")["ok"]
        second = handle("grade-reset")                       # the clean start's retry, after the creds
        if grade_resets == 1:
            assert second["error"] == "grade-reset already done for this step"
            assert calls == [("grade_reset", False), ("creds",)]
            continue
        assert second["ok"]
        assert handle("verifier-creds")["ok"]                # a new grader identity after the retry
        assert handle("grade-reset")["error"] == "grade-reset already done for this step"
        assert handle("verifier-done")["ok"] and handle("verifier-done")["error"].endswith("already done for this step")
        # the retry revokes the first grader identity before the restore
        assert calls == [("grade_reset", False), ("creds",), ("done",), ("grade_reset", True), ("creds",), ("done",)]


def _clean_start_harness(tmp_path, command, grade_reset_ok=True):
    """lib_clean_start.sh's clean_start with the step script's helpers stubbed: what it asks the
    controller and how it ends."""
    log = tmp_path / "calls.log"
    script = tmp_path / "harness.sh"
    script.write_text(f"""set -uo pipefail
WORK={tmp_path}; TICKET_DIR={tmp_path}; ERROR=""; CREDS_ISSUED=1; ATLAS_VERIFY_TOKEN=tok
ODYSSEY_CLEAN_START={json.dumps(command)}
log() {{ :; }}
ctl_request() {{ echo "ctl $1" >> {log}; [ {1 if grade_reset_ok else 0} = 1 ] && echo '{{"ok": true}}' || {{ echo '{{"ok": false}}'; return 1; }}; }}
grader_exec() {{ shift; (cd "$GRADER_CWD" && "$@"); }}
refetch() {{ echo "fetch" >> {log}; CREDS_ISSUED=1; }}
{(HERE / "templates" / "lib_clean_start.sh").read_text()}
clean_start refetch; code=$?
echo "code=$code error=$ERROR" >> {log}
""")
    subprocess.run(["bash", str(script)], check=True, timeout=60)
    return log.read_text().splitlines()


def test_clean_start_passes_retries_once_then_voids(tmp_path):
    for name, command, expected in (
            ("pass", "true", ["code=0 error="]),
            ("once", 'test -f "$WORK/once" || { touch "$WORK/once"; exit 1; }', ["ctl grade-reset", "fetch", "code=0 error="]),
            ("never", "echo mismatch; exit 3", ["ctl grade-reset", "fetch", "code=1 error=clean start failed"])):
        where = tmp_path / name
        where.mkdir()
        assert _clean_start_harness(where, command) == expected, name
    where = tmp_path / "noreset"
    where.mkdir()
    lines = _clean_start_harness(where, "exit 1", grade_reset_ok=False)
    assert lines[0] == "ctl grade-reset" and lines[-1].startswith("code=1 error=clean start failed (and its retry")
    assert (tmp_path / "never" / "clean-start-1.log").read_text() == "mismatch\n"
    nothing = tmp_path / "none"
    nothing.mkdir()
    assert _clean_start_harness(nothing, "") == ["code=0 error="]
