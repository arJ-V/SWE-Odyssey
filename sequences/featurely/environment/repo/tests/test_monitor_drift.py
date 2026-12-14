"""Drift (ADR 0009, 0010): bins from the reference, PSI, and the check against a saved dataset's file,
with an SDK double serving fixture customers."""

import datetime as dt
import math
import random

import pytest

from featurely import config
from featurely.datasets import store as datasets
from featurely.monitor import context, drift, spec
from featurely.offline import db
from monitor_fakes import BASKET, SESSIONS, FakeClient, FakeRedis, day, ids

POPULATION = ids(1, 400)


# --- bins and PSI -------------------------------------------------------------------------------------

def test_few_distinct_values_get_a_bin_each():
    bins = drift.binning([0, 1, 1, 2, None, 2, 3], 10)
    assert not bins.numeric and bins.categories == (0, 1, 2, 3)
    assert bins.index(2) == 2 and bins.index(7) == bins.labels().index(drift.OTHER)
    assert bins.index(None) == bins.labels().index(drift.MISSING)


def test_many_values_get_equal_frequency_bins():
    values = list(range(1000))
    bins = drift.binning(values, 10)
    assert bins.numeric and len(bins.edges) == 9
    found = drift.shares(values, bins)
    assert all(abs(s - 0.1) < 0.002 for s in found[:-1]) and found[-1] == 0.0


def test_ties_do_not_make_empty_bins():
    values = [0.0] * 600 + [float(i) for i in range(1, 401)]
    bins = drift.binning(values, 10)
    assert list(bins.edges) == sorted(set(bins.edges)) and bins.edges[0] == 0.0
    assert drift.shares(values, bins)[0] == 0.6


def test_bools_and_strings_are_categories():
    assert drift.binning([True, False, True], 10).categories == (0, 1)
    assert drift.binning(["ios", "web", "ios"], 10).categories == ("ios", "web")
    assert drift.binning([None, None], 10) is None


def test_psi_is_zero_for_the_same_shares_and_grows_with_the_shift():
    same = [0.25, 0.25, 0.5]
    assert drift.psi(same, same) == 0.0
    small, large = drift.psi(same, [0.3, 0.25, 0.45]), drift.psi(same, [0.6, 0.2, 0.2])
    assert 0 < small < 0.1 < 0.25 < large
    expected = (0.6 - 0.25) * math.log(0.6 / 0.25) + (0.2 - 0.25) * math.log(0.2 / 0.25) + (0.2 - 0.5) * math.log(0.2 / 0.5)
    assert large == pytest.approx(expected)
    assert drift.psi([1.0, 0.0], [1.0, 0.0]) == 0.0, "an empty bin on both sides costs nothing"
    assert drift.psi([1.0, 0.0], [0.5, 0.5]) > 1, "an empty reference bin is floored, not divided by"


# --- against a saved dataset ----------------------------------------------------------------------------

def _save_dataset(cfg, name, columns: dict[str, list], refs, saved_at, fmt="parquet"):
    cfg.train_dir.mkdir(parents=True, exist_ok=True)
    con = db.connect(cfg, database=":memory:")
    try:
        rows = len(next(iter(columns.values())))
        con.execute("CREATE TABLE t (customer_id VARCHAR, " + ", ".join(f'"{c}" DOUBLE' for c in columns) + ")")
        con.executemany(f"INSERT INTO t VALUES ({', '.join('?' * (len(columns) + 1))})",
                        [(f"d_{i:04d}", *[columns[c][i] for c in columns]) for i in range(rows)])
        target = cfg.train_dir / f"{name}.{fmt}"
        con.execute(f"COPY t TO '{target}' ({'FORMAT PARQUET' if fmt == 'parquet' else 'HEADER, DELIMITER ' + repr(',')})")
    finally:
        con.close()
    store_con = db.connect(cfg)
    db.ensure_schema(store_con)
    store_con.close()
    datasets.insert(cfg, datasets.Spec(name=name, saved_at=saved_at, owner="growth-ml", note=None,
                                       labels_path="labels/x.csv", labels_sha256="0" * 64, refs=tuple(refs),
                                       rule="latest_run", pins={}, format=fmt, rows=rows, content_sha256="0" * 64))


@pytest.fixture()
def cfg(tmp_path, monkeypatch):
    monkeypatch.setenv("FEATURELY_HOME", str(tmp_path))
    monkeypatch.setenv("FEATURELY_NOW", "2026-01-10T06:00:00Z")
    cfg = config.load()
    cfg._redis = FakeRedis()
    draw = random.Random(7)
    sessions = [float(draw.randint(0, 30)) for _ in range(500)]
    baskets = [draw.gauss(4000, 800) for _ in range(500)]
    _save_dataset(cfg, "churn_fixture_old", {"customer_sessions_30d__v1": [0.0] * 500}, [SESSIONS],
                  dt.datetime(2025, 12, 5))
    _save_dataset(cfg, "churn_fixture", {"customer_sessions_30d__v1": sessions, "customer_avg_basket_30d__v1": baskets},
                  [SESSIONS, BASKET], dt.datetime(2026, 1, 1))
    return cfg


def _client(sessions, baskets=None):
    values = {}
    for i, entity in enumerate(POPULATION):
        values[entity] = {SESSIONS: sessions(i)}
        if baskets:
            values[entity][BASKET] = baskets(i)
    return FakeClient(values, {"customer_core": POPULATION})


def _ctx(cfg, client, refs=(SESSIONS,), **settings):
    return context.make(cfg, at=day(10, 6), refs=list(refs), client=client,
                        spec=spec.parse({"settings": settings} if settings else {}))


def test_the_reference_is_the_latest_dataset_holding_the_version(cfg):
    dataset, why = drift.reference_dataset(cfg, SESSIONS)
    assert dataset.name == "churn_fixture" and why == ""
    assert drift.reference_dataset(cfg, SESSIONS, "churn_fixture_old")[0].name == "churn_fixture_old"
    assert "does not hold" in drift.reference_dataset(cfg, BASKET, "churn_fixture_old")[1]
    assert drift.reference_dataset(cfg, "customer_refunds_90d@1")[1] == "no saved dataset holds it"


def test_serving_what_the_model_was_trained_on(cfg):
    draw = random.Random(7)
    same = [draw.randint(0, 30) for _ in range(400)]
    found = {m.metric: m for m in drift.measure(_ctx(cfg, _client(lambda i: same[i])))}
    assert found["psi"].value < 0.1 and found["psi"].note == "against churn_fixture"
    assert found["served_missing_rate"].value == 0.0


def test_a_shifted_population_and_missing_values(cfg):
    client = _client(lambda i: None if i % 2 else 40)
    found = {m.metric: m for m in drift.measure(_ctx(cfg, client))}
    assert found["psi"].value > 0.25
    assert found["served_missing_rate"].value == 0.5
    ctx = _ctx(cfg, client)
    comparison = drift.compare(ctx, ctx.registry.version(SESSIONS))
    assert comparison.served_missing == 200 and comparison.served_rows == 400
    assert comparison.served_shares[0] == 0.5, "missing values are served as the policy's 0, the lowest bin"
    assert comparison.table()[0].split() == ["bin", "reference", "served"]


def test_too_few_rows_and_no_reference_are_notes(cfg):
    client = _client(lambda i: 3)
    found = {m.metric: m for m in drift.measure(_ctx(cfg, client, drift={"min_rows": 450, "sample": 2000}))}
    assert found["psi"].value is None and "too few rows" in found["psi"].note
    refunds = {m.metric: m for m in drift.measure(_ctx(cfg, client, refs=("customer_refunds_90d@1",)))}
    assert refunds["psi"].value is None and refunds["psi"].note == "no saved dataset holds it"


def test_a_dataset_whose_file_is_gone(cfg):
    (cfg.train_dir / "churn_fixture.parquet").unlink()
    found = {m.metric: m for m in drift.measure(_ctx(cfg, _client(lambda i: 3)))}
    assert found["psi"].value is None and "its file is not in" in found["psi"].note


def test_the_sample_is_repeatable_and_bounded(cfg):
    calls = []

    class Counting(FakeClient):
        def get(self, entity_ids, refs, *, fill=True):
            calls.append(list(entity_ids))
            return super().get(entity_ids, refs, fill=fill)

    client = Counting(_client(lambda i: i % 7).values, {"customer_core": POPULATION})
    for _ in range(2):
        drift.measure(_ctx(cfg, client, drift={"sample": 250, "min_rows": 200}))
    assert len(calls[0]) == 250 and calls[0] == calls[1]


def test_numeric_columns_and_a_csv_dataset(cfg):
    draw = random.Random(3)
    _save_dataset(cfg, "basket_fixture", {"customer_avg_basket_30d__v1": [draw.gauss(4000, 800) for _ in range(500)]},
                  [BASKET], dt.datetime(2026, 1, 5), fmt="csv")
    alike = _client(lambda i: 3, baskets=lambda i: random.Random(i).gauss(4000, 800))
    moved = _client(lambda i: 3, baskets=lambda i: random.Random(i).gauss(6000, 800))
    psi_alike = {m.metric: m for m in drift.measure(_ctx(cfg, alike, refs=(BASKET,)))}["psi"]
    psi_moved = {m.metric: m for m in drift.measure(_ctx(cfg, moved, refs=(BASKET,)))}["psi"]
    assert psi_alike.note == "against basket_fixture" and psi_alike.value < 0.1 < 0.25 < psi_moved.value


def test_served_values_are_sampled_from_every_view_of_the_entity(cfg):
    client = FakeClient({}, {"customer_core": ids(1, 100), "customer_refunds": ids(50, 400), "zone_demand": ["z_a_01"]})
    ctx = _ctx(cfg, client)
    assert drift.population(ctx, ctx.registry.version(SESSIONS)) == POPULATION
