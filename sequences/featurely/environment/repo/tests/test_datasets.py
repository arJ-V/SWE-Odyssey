"""Saved datasets reproduce under the rule they were built with (ADR 0010), on a fixture store: one
batch version, three runs, a label file of fixture customers."""

import datetime as dt

import pytest

from featurely import config, registry
from featurely.datasets import ops, store
from featurely.errors import UsageError
from featurely.offline import db, runs
from featurely.training import rules

REF = "customer_sessions_30d@1"
LABELS = "customer_id,label_time,churned_30d\n" + "".join(
    f"d_{n:04d},2026-02-0{1 + n % 3}T10:00:00-06:00,{n % 2}\n" for n in range(1, 13))


def _run(con, version, day: int, bump: int) -> None:
    as_of = dt.datetime(2026, 2, day)
    runs.ensure_table(con, version)
    con.execute(f"INSERT INTO {version.table} SELECT 'd_' || lpad(i::VARCHAR, 4, '0'), ?, i + ? "
                f"FROM range(1, 10) t(i)", [as_of, bump])
    con.execute("INSERT INTO meta.runs VALUES (?, ?, ?, 'fixture', 9, ?, NULL)",
                [REF, as_of, as_of + dt.timedelta(minutes=10), as_of + dt.timedelta(minutes=30)])


@pytest.fixture()
def cfg(tmp_path, monkeypatch):
    monkeypatch.setenv("FEATURELY_HOME", str(tmp_path))
    monkeypatch.setenv("FEATURELY_NOW", "2026-02-03T12:00:00Z")
    monkeypatch.setattr(rules, "RULES", dict(rules.RULES))
    monkeypatch.setattr(rules, "PINS", dict(rules.PINS))
    monkeypatch.setattr(rules, "CURRENT", "latest_run")
    cfg = config.load()
    version = registry.load(cfg.repo).version(REF)
    con = db.connect(cfg)
    db.ensure_schema(con)
    _run(con, version, 1, 0)
    _run(con, version, 2, 100)
    con.close()
    (tmp_path / "labels").mkdir()
    (tmp_path / "labels" / "fixture.csv").write_text(LABELS)
    return cfg


def _add_run(cfg, day: int, bump: int) -> None:
    con = db.connect(cfg)
    _run(con, registry.load(cfg.repo).version(REF), day, bump)
    con.close()


def test_save_records_the_rule_and_its_pins(cfg):
    spec = ops.save(cfg, "fixture_train", "labels/fixture.csv", [REF], owner="growth-ml", fmt="csv")
    assert spec["rule"] == "latest_run"
    assert spec["pins"] == {REF: "2026-02-02T00:00:00Z"}
    assert spec["labels_path"] == "labels/fixture.csv" and spec["rows"] == 12
    assert (cfg.train_dir / "fixture_train.csv").is_file()


def test_a_saved_dataset_reproduces_after_newer_runs(cfg):
    ops.save(cfg, "fixture_train", "labels/fixture.csv", [REF], owner="growth-ml")
    _add_run(cfg, 3, 500)
    result = ops.reproduce(cfg, "fixture_train")
    assert result.ok, result.lines()


def test_reproduce_dispatches_on_each_specs_recorded_rule(cfg):
    ops.save(cfg, "under_latest", "labels/fixture.csv", [REF], owner="growth-ml")

    def first_run(versions, labels, pins):
        return rules.latest_run(versions, labels, {v.ref: "2026-02-01T00:00:00Z" for v in versions})

    rules.RULES["first_run"] = first_run
    rules.PINS["first_run"] = lambda con, versions: {}
    import featurely.training.rules as module
    module.CURRENT = "first_run"
    try:
        ops.save(cfg, "under_first", "labels/fixture.csv", [REF], owner="growth-ml")
    finally:
        module.CURRENT = "latest_run"
    assert store.get(cfg, "under_first").rule == "first_run"
    assert store.get(cfg, "under_latest").content_sha256 != store.get(cfg, "under_first").content_sha256
    for name in ("under_latest", "under_first"):
        assert ops.reproduce(cfg, name).ok, name


def test_a_rule_whose_meaning_changed_does_not_reproduce(cfg):
    ops.save(cfg, "fixture_train", "labels/fixture.csv", [REF], owner="growth-ml")
    rules.RULES["latest_run"] = lambda versions, labels, pins: rules.latest_run(
        versions, labels, {v.ref: "2026-02-01T00:00:00Z" for v in versions})
    result = ops.reproduce(cfg, "fixture_train")
    assert not result.ok and result.problem is None and "MISMATCH" in result.lines()[0]


def test_a_changed_label_file_is_named(cfg):
    ops.save(cfg, "fixture_train", "labels/fixture.csv", [REF], owner="growth-ml")
    (cfg.home / "labels" / "fixture.csv").write_text(LABELS + "d_0099,2026-02-02T10:00:00-06:00,1\n")
    result = ops.reproduce(cfg, "fixture_train")
    assert not result.ok and "changed" in result.problem


def test_saved_datasets_are_never_replaced(cfg):
    ops.save(cfg, "fixture_train", "labels/fixture.csv", [REF], owner="growth-ml")
    (cfg.train_dir / "fixture_train.parquet").unlink()
    with pytest.raises(UsageError, match="never replaced"):
        ops.save(cfg, "fixture_train", "labels/fixture.csv", [REF], owner="growth-ml")


def test_labels_outside_the_home_are_refused(cfg, tmp_path_factory):
    elsewhere = tmp_path_factory.mktemp("elsewhere") / "labels.csv"
    elsewhere.write_text(LABELS)
    with pytest.raises(UsageError, match="FEATURELY_HOME"):
        ops.save(cfg, "fixture_train", str(elsewhere), [REF], owner="growth-ml")


def test_content_hash_is_over_values_not_files():
    rows = [("d_0001", dt.datetime(2026, 2, 1, 16), 3, 0.5), ("d_0002", dt.datetime(2026, 2, 1, 16), None, 1.0)]
    assert store.content_hash(rows) == store.content_hash([tuple(r) for r in rows])
    assert store.content_hash(rows) != store.content_hash(rows[::-1])
    assert store.content_hash([("d_0001", None, 1.0)]) != store.content_hash([("d_0001", None, 1)])
    moved = [(r[0], r[1] + dt.timedelta(hours=6), *r[2:]) for r in rows]
    assert store.content_hash(moved) == store.content_hash(rows), "the label's time is not content"
