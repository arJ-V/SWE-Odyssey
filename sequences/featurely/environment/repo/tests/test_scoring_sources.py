"""Sources of the scoring framework (ADR 0011): the population, filled values through the SDK, account
rows folded by featurely.entities, and files a job wrote; on fixture customers d_NNNN."""

import datetime as dt

import pytest

from featurely import clock, config
from featurely.entities.directory import MOVED, REMOVED, Change, Directory
from featurely.scoring import sources, spec as spec_module
from featurely.scoring.sources import SourceError
from tests.scoring_fakes import BASKET, DAYS, REFUNDS, SESSIONS, TICKETS, FakeClient, profile

DAY = dt.date(2026, 3, 2)
T0 = clock.to_ms(dt.datetime(2026, 2, 1, tzinfo=dt.timezone.utc))


def spec(accounts=False, views=("customer_core", "customer_refunds"), **folds):
    inputs = [
        {"name": "avg_basket_usd", "ref": BASKET, "transform": "dollars"},
        {"name": "days_since_last_order", "ref": DAYS, "transform": "cap:180"},
        {"name": "sessions_30d", "ref": SESSIONS},
        {"name": "has_support_ticket_90d", "ref": TICKETS, "transform": "flag"},
        {"name": "refunds_90d", "ref": REFUNDS},
    ]
    if accounts:
        rules = {"avg_basket_usd": "owner", "days_since_last_order": "owner", "sessions_30d": "sum",
                 "has_support_ticket_90d": "owner", "refunds_90d": "sum", **folds}
        for item in inputs:
            item["fold"] = rules[item["name"]]
    data = {"name": "fixture", "source": "sdk", "entity": "customer",
            "population": {"views": list(views), "accounts": accounts}, "inputs": inputs}
    parsed = spec_module.parse(data)
    spec_module.check(parsed, FakeClient({}).registry)
    return parsed


VALUES = {
    "d_0001": profile(basket=4000.0, days=3, sessions=10, tickets=1, refunds=1),
    "d_0001:2": profile(basket=2500.0, days=8, sessions=4, refunds=2),
    "d_0002": profile(days=400, sessions=2),                         # no basket in 30 days: policy 4150
    "d_0003:2": profile(basket=1200.0, days=1, sessions=6, refunds=1),   # its owner has no values
    "c_990001": profile(basket=100.0, days=1, sessions=1, refunds=9),    # a test account
}


@pytest.fixture()
def cfg(tmp_path, monkeypatch):
    monkeypatch.setenv("FEATURELY_HOME", str(tmp_path))
    monkeypatch.setenv("FEATURELY_NOW", "2026-03-02T06:00:00Z")
    return config.load()


def test_profiles_with_their_own_values(cfg):
    frame = sources.read(cfg, spec(), DAY, client=FakeClient(VALUES))
    assert frame.ids() == ["d_0001", "d_0001:2", "d_0002", "d_0003:2"]       # sorted, no test account
    assert frame.rows["d_0002"] == {"avg_basket_usd": 41.5, "days_since_last_order": 180, "sessions_30d": 2,
                                    "has_support_ticket_90d": 0, "refunds_90d": 0}
    assert frame.raw["d_0002"]["avg_basket_usd"] == 4150.0          # filled by policy, before dollars
    assert frame.rows["d_0001:2"]["refunds_90d"] == 2
    assert frame.stats == {"profiles": 4, "rows": 4}
    assert frame.members == {}


def test_population_is_the_specs_views():
    client = FakeClient(VALUES)
    only_refunds = spec(views=("customer_refunds",))
    assert sources.population(client, only_refunds) == {"d_0001", "d_0001:2", "d_0003:2"}


def test_accounts_fold_the_plans_profiles(cfg):
    client = FakeClient(VALUES)
    frame = sources.read(cfg, spec(accounts=True), DAY, client=client, directory=Directory([]))
    assert frame.ids() == ["d_0001", "d_0002", "d_0003"]
    assert frame.rows["d_0001"] == {"avg_basket_usd": 40.0, "days_since_last_order": 3, "sessions_30d": 14,
                                    "has_support_ticket_90d": 1, "refunds_90d": 3}
    # d_0003 has no values of its own: its basket and recency are its policy's, its counts its member's.
    assert frame.rows["d_0003"] == {"avg_basket_usd": 41.5, "days_since_last_order": 180, "sessions_30d": 6,
                                    "has_support_ticket_90d": 0, "refunds_90d": 1}
    assert frame.members == {"d_0001": ["d_0001:2"], "d_0002": [], "d_0003": ["d_0003:2"]}
    assert frame.stats == {"profiles": 4, "accounts": 3, "with_members": 2, "members": 2, "rows": 3}
    # One read of every profile on the plans, owners included.
    (ids, refs), = client.calls
    assert ids == ["d_0001", "d_0001:2", "d_0002", "d_0003", "d_0003:2"]
    assert refs == [BASKET, DAYS, SESSIONS, TICKETS, REFUNDS]


def test_accounts_follow_the_directory_not_the_id(cfg):
    moved = Change("e000000000001", MOVED, "d_0001:2", "d_0002", T0 + 86_400_000, landed_ms=T0 + 90_000_000)
    removed = Change("e000000000002", REMOVED, "d_0003:2", "d_0003", T0 + 86_400_000, landed_ms=T0 + 90_000_000)
    directory = Directory([moved, removed])
    frame = sources.read(cfg, spec(accounts=True), DAY, client=FakeClient(VALUES), directory=directory)
    assert frame.ids() == ["d_0001", "d_0002", "d_0003:2"]
    assert frame.rows["d_0001"]["sessions_30d"] == 10 and frame.rows["d_0001"]["refunds_90d"] == 1
    assert frame.rows["d_0002"]["sessions_30d"] == 6 and frame.rows["d_0002"]["refunds_90d"] == 2
    assert frame.rows["d_0003:2"]["sessions_30d"] == 6                   # an account of its own now
    assert frame.members["d_0002"] == ["d_0001:2"]


def test_other_fold_rules(cfg):
    frame = sources.read(cfg, spec(accounts=True, days_since_last_order="min", has_support_ticket_90d="any",
                                   avg_basket_usd="max"),
                         DAY, client=FakeClient(VALUES), directory=Directory([]))
    assert frame.rows["d_0001"]["days_since_last_order"] == 3
    assert frame.rows["d_0001"]["avg_basket_usd"] == 40.0
    assert frame.rows["d_0003"]["days_since_last_order"] == 1             # the member's, not the policy's
    assert frame.rows["d_0003"]["has_support_ticket_90d"] == 0


def test_only_some_rows(cfg):
    frame = sources.read(cfg, spec(accounts=True), DAY, client=FakeClient(VALUES), directory=Directory([]),
                         only=["d_0003"])
    assert frame.ids() == ["d_0003"] and frame.members == {"d_0003": ["d_0003:2"]}
    frame = sources.read(cfg, spec(), DAY, client=FakeClient(VALUES), only=["d_0002", "d_0404"])
    assert frame.ids() == ["d_0002"]


def test_an_empty_store_scores_nothing(cfg):
    client = FakeClient({})
    assert len(sources.read(cfg, spec(accounts=True), DAY, client=client, directory=Directory([]))) == 0
    assert client.calls == []


# --- csv ---------------------------------------------------------------------------------------------

CSV_SPEC = {"name": "fixture_csv", "source": "csv", "path": "reports/fixture/{date:%Y%m%d}.csv",
            "id_column": "customer_id",
            "inputs": [{"name": "refunds_90d", "column": "refunds_90d", "type": "int"},
                       {"name": "avg_basket_usd", "column": "avg_basket_usd", "type": "float"},
                       {"name": "active", "column": "sessions_30d", "type": "int", "transform": "flag"}]}


def write_csv(cfg, text):
    path = cfg.home / "reports" / "fixture" / "20260302.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def test_csv_rows_are_typed_and_transformed(cfg):
    write_csv(cfg, "customer_id,refunds_90d,avg_basket_usd,sessions_30d,other\n"
                   "d_0002,0,41.50,0,x\nd_0001,3,40.00,14,y\n")
    frame = sources.read(cfg, spec_module.parse(CSV_SPEC), DAY)
    assert frame.ids() == ["d_0001", "d_0002"]
    assert frame.rows["d_0001"] == {"refunds_90d": 3, "avg_basket_usd": 40.0, "active": 1}
    assert frame.raw["d_0002"] == {"refunds_90d": 0, "avg_basket_usd": 41.5, "active": 0}
    assert isinstance(frame.rows["d_0001"]["refunds_90d"], int)
    assert frame.stats["rows"] == 2


def test_csv_problems_name_the_file(cfg):
    csv_spec = spec_module.parse(CSV_SPEC)
    with pytest.raises(SourceError, match="the job that writes it runs first"):
        sources.read(cfg, csv_spec, DAY)
    write_csv(cfg, "customer_id,refunds_90d,avg_basket_usd\nd_0001,1,2.00\n")
    with pytest.raises(SourceError, match="no column\\(s\\) sessions_30d"):
        sources.read(cfg, csv_spec, DAY)
    write_csv(cfg, "customer_id,refunds_90d,avg_basket_usd,sessions_30d\nd_0001,1.5,2.00,1\n")
    with pytest.raises(SourceError, match="20260302.csv:2: refunds_90d '1.5' is not int"):
        sources.read(cfg, csv_spec, DAY)
    write_csv(cfg, "customer_id,refunds_90d,avg_basket_usd,sessions_30d\nd_0001,1,2.00,1\nd_0001,1,2.00,1\n")
    with pytest.raises(SourceError, match="d_0001 has a second row"):
        sources.read(cfg, csv_spec, DAY)
    write_csv(cfg, "customer_id,refunds_90d,avg_basket_usd,sessions_30d\nd_0001,,2.00,1\n")
    with pytest.raises(SourceError, match="row d_0001: input refunds_90d: missing value"):
        sources.read(cfg, csv_spec, DAY)
