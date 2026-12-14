"""Scoring jobs (ADR 0011): declared jobs resolve, run writes sorted lines and a manifest, a job refuses
undeclared reads and a model its spec cannot feed, explain and diff; `featctl score` on fixtures."""

import datetime as dt
import json
import shutil

import pytest
import yaml

from featurely import config
from featurely.errors import UsageError
from featurely.scoring import cli, compare, jobs, spec as spec_module
from featurely.scoring.models import ModelError
from tests.scoring_fakes import FakeClient, profile

DAY = dt.date(2026, 3, 2)
REPO = config.REPO
VALUES = {
    "d_0001": profile(basket=8200.0, days=2, sessions=30, refunds=0),
    "d_0002": profile(days=200, sessions=0, refunds=4),
    "d_0003": profile(basket=1500.0, days=40, sessions=12, refunds=3),
    "d_0004:2": profile(basket=6000.0, days=12, sessions=8, refunds=6),
    "c_990002": profile(basket=100.0, days=1, sessions=1, refunds=9),
}


@pytest.fixture()
def cfg(tmp_path, monkeypatch):
    monkeypatch.setenv("FEATURELY_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("FEATURELY_NOW", "2026-03-02T06:00:00Z")
    return config.load()


@pytest.fixture()
def repo(tmp_path):
    """A copy of the repository's registry and models, to change a job's declarations in."""
    out = tmp_path / "repo"
    for part in ("registry", "models", "featurely.yaml"):
        source = REPO / part
        (shutil.copytree if source.is_dir() else shutil.copy)(source, out / part)
    return out


def test_declared_jobs_resolve():
    declared = jobs.declared(REPO)
    assert {"basket-propensity", "refund-watch"} <= set(declared)
    for job in declared.values():
        plan = jobs.resolve(REPO, job)
        assert plan.id_column == "customer_id"
        assert set(plan.model.inputs) <= set(plan.spec.names)


def test_run_writes_sorted_lines_and_a_manifest(cfg):
    result = jobs.run(cfg, "basket-propensity", DAY, client=FakeClient(VALUES))
    assert result.path == cfg.home / "scores" / "basket_propensity" / "20260302.jsonl"
    lines = jobs.read_output(result.path)
    assert [line["customer_id"] for line in lines] == ["d_0001", "d_0002", "d_0003", "d_0004:2"]
    assert all(set(line) == {"customer_id", "score", "model"} for line in lines)
    assert all(line["model"] == "basket_propensity_v1" for line in lines)
    by_id = {line["customer_id"]: line["score"] for line in lines}
    assert by_id["d_0001"] > by_id["d_0003"] > by_id["d_0002"]
    manifest = json.loads(jobs.manifest_path(result.path).read_text())
    plan = jobs.resolve(REPO, jobs.get(REPO, "basket-propensity"))
    assert manifest["rows"] == 4 and manifest["spec_sha256"] == plan.spec.hash
    assert manifest["model_sha256"] == plan.model.digest and manifest["at"] == "2026-03-02T06:00:00Z"
    assert manifest["summary"]["scores"] == 4 and manifest["summary"]["min"] == min(by_id.values())
    assert "d_0001" not in json.dumps(manifest)               # a manifest names no customer
    assert not list(result.path.parent.glob(".*.part"))


def test_a_rule_pack_job(cfg):
    result = jobs.run(cfg, "refund-watch", DAY, client=FakeClient(VALUES))
    lines = {line["customer_id"]: line for line in jobs.read_output(result.path)}
    assert lines["d_0001"]["action"] == "none" and lines["d_0001"]["rules"] == []
    assert lines["d_0002"]["action"] == "watch" and lines["d_0002"]["rules"] == ["refunds_after_leaving"]
    assert lines["d_0003"]["action"] == "watch"
    assert set(lines["d_0003"]["rules"]) == {"small_basket_refunder", "refunds_after_leaving"}
    assert lines["d_0004:2"]["action"] == "review"
    assert result.manifest["summary"] == {"actions": {"none": 1, "review": 1, "watch": 2}}


def test_out_writes_a_scratch_file_and_leaves_the_nights(cfg, tmp_path):
    scratch = tmp_path / "scratch.jsonl"
    jobs.run(cfg, "basket-propensity", DAY, client=FakeClient(VALUES), out=scratch)
    assert scratch.is_file() and jobs.manifest_path(scratch).is_file()
    assert not (cfg.home / "scores").exists()


def test_a_job_refuses_reads_its_consumer_does_not_declare(repo):
    path = repo / "registry" / "consumers.yaml"
    data = yaml.safe_load(path.read_text())
    data["consumers"]["basket_propensity"]["reads"].remove("customer_refunds_90d@1")
    path.write_text(yaml.safe_dump(data))
    with pytest.raises(spec_module.SpecError, match="reads customer_refunds_90d@1, not declared for basket_propensity"):
        jobs.resolve(repo, jobs.get(repo, "basket-propensity"))


def test_a_job_refuses_a_model_its_spec_cannot_feed(repo):
    path = repo / "models" / "specs" / "basket_propensity.yaml"
    data = yaml.safe_load(path.read_text())
    data["inputs"] = [i for i in data["inputs"] if i["name"] != "sessions_30d"]
    path.write_text(yaml.safe_dump(data))
    with pytest.raises(ModelError, match="takes sessions_30d, which spec basket_propensity does not give"):
        jobs.resolve(repo, jobs.get(repo, "basket-propensity"))


@pytest.mark.parametrize("change, message", [
    ({"output": "scores/x.jsonl"}, "names the day once"),
    ({"output": "/tmp/{date:%Y%m%d}.jsonl"}, "stays inside it"),
    ({"output": "scores/{date:%Y%m%d}.csv"}, "JSON lines"),
    ({"model": None}, "needs model"),
])
def test_job_declarations_are_checked(repo, change, message):
    path = repo / "models" / "jobs.yaml"
    data = yaml.safe_load(path.read_text())
    data["jobs"]["basket-propensity"].update(change)
    path.write_text(yaml.safe_dump(data))
    with pytest.raises(jobs.JobError, match=message):
        jobs.declared(repo)


def test_unknown_job():
    with pytest.raises(jobs.JobError, match="no scoring job 'churn-nightly'.*basket-propensity"):
        jobs.get(REPO, "churn-nightly")


def test_explain_one_row(cfg):
    data = jobs.explain(cfg, "basket-propensity", DAY, "d_0002", client=FakeClient(VALUES))
    assert data["raw"]["avg_basket_usd"] == 4150.0 and data["inputs"]["avg_basket_usd"] == 41.5
    assert data["explain"]["points"]["days_since_last_order"] == 0
    with pytest.raises(UsageError, match="not a row of spec basket_propensity"):
        jobs.explain(cfg, "basket-propensity", DAY, "c_990002", client=FakeClient(VALUES))


# --- diff ----------------------------------------------------------------------------------------------

def write_lines(path, records):
    path.write_text("".join(json.dumps(r) + "\n" for r in records))
    return path


def test_diff_by_row_id(tmp_path):
    a = write_lines(tmp_path / "a.jsonl", [{"customer_id": "d_0001", "score": 0.5, "model": "m"},
                                          {"customer_id": "d_0002", "score": 0.25, "model": "m"},
                                          {"customer_id": "d_0003", "score": 0.1, "model": "m"}])
    b = write_lines(tmp_path / "b.jsonl", [{"customer_id": "d_0001", "score": 0.5, "model": "m"},
                                          {"customer_id": "d_0002", "score": 0.75, "model": "m"},
                                          {"customer_id": "d_0004", "score": 0.3, "model": "m"}])
    result = compare.diff_files(a, b)
    assert (result.added, result.removed, result.same) == (["d_0004"], ["d_0003"], 1)
    assert result.changed == [("d_0002", 0.25, 0.75)] and not result.clean
    assert compare.diff_files(a, a).clean
    assert compare.diff_files(a, b, tolerance=1.0).changed == []


def test_diff_of_rule_packs_compares_actions_and_rules(tmp_path):
    a = write_lines(tmp_path / "a.jsonl", [{"customer_id": "d_0001", "action": "watch", "rules": ["x"], "pack": "p"}])
    b = write_lines(tmp_path / "b.jsonl", [{"customer_id": "d_0001", "action": "watch", "rules": ["x", "y"],
                                            "pack": "p"}])
    assert compare.diff_files(a, b).changed == [("d_0001", ("watch", ("x",)), ("watch", ("x", "y")))]


def test_diff_refuses_two_lines_for_one_id(tmp_path):
    a = write_lines(tmp_path / "a.jsonl", [{"customer_id": "d_0001", "score": 0.5}] * 2)
    with pytest.raises(UsageError, match="d_0001 has two lines"):
        compare.diff_files(a, a)


# --- the command ------------------------------------------------------------------------------------

def test_score_check_is_clean_on_the_repository(capsys):
    assert cli.check_all(REPO) == []
    assert cli.main(["check"]) == 0
    assert "agree" in capsys.readouterr().out


def test_score_list_and_show(capsys):
    assert cli.main(["list", "--json"]) == 0
    listed = json.loads(capsys.readouterr().out)
    assert listed["jobs"]["refund-watch"]["model"] == "rules/refund_watch"
    assert listed["specs"] == spec_module.names(REPO) and "rules/care_flags" in listed["models"]
    assert cli.main(["show", "basket-propensity", "--json"]) == 0
    shown = json.loads(capsys.readouterr().out)
    assert shown["spec"]["population"]["views"] == ["customer_core"]
    assert [i["name"] for i in shown["spec"]["inputs"]] == ["avg_basket_usd", "sessions_30d",
                                                           "days_since_last_order", "refunds_90d"]


def test_score_show_with_a_day_needs_that_nights_manifest(cfg, capsys):
    assert cli.main(["show", "basket-propensity", "--date", "2026-03-02"]) == 2
    assert "has not run for that day" in capsys.readouterr().err
    jobs.run(cfg, "basket-propensity", DAY, client=FakeClient(VALUES))
    assert cli.main(["show", "basket-propensity", "--date", "2026-03-02", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["manifest"]["rows"] == 4


def test_score_diff_exit_codes(tmp_path, capsys):
    a = write_lines(tmp_path / "a.jsonl", [{"customer_id": "d_0001", "score": 0.5, "model": "m"}])
    b = write_lines(tmp_path / "b.jsonl", [{"customer_id": "d_0001", "score": 0.6, "model": "m"}])
    assert cli.main(["diff", str(a), str(a)]) == 0
    assert cli.main(["diff", str(a), str(b)]) == 1
    assert "d_0001: 0.5 -> 0.6" in capsys.readouterr().out
    assert cli.main(["diff", str(a), str(b), "--tolerance", "0.2"]) == 0


def test_score_transforms(capsys):
    assert cli.main(["transforms"]) == 0
    assert "dollars" in capsys.readouterr().out
