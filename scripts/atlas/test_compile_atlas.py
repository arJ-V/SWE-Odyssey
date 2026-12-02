"""Offline tests of the atlas-commerce generator (no Docker).

    uv run --python 3.12 python -m pytest -q scripts/atlas/test_compile_atlas.py
"""

from __future__ import annotations

import json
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
