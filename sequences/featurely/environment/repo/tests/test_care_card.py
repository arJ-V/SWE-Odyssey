"""Customer care's account card (consumers/care_card): cards from the card's input spec, talking points
from care's rule pack, the plan's profile count by the accounts as known now; on fixture customers."""

import datetime as dt
import json

import pytest

from consumers.care_card import card as card_module, main as care_card
from featurely import clock, config
from featurely.entities.directory import MOVED, Change, Directory
from featurely.scoring import models, sources, spec as spec_module
from tests.scoring_fakes import FakeClient, profile

DAY = dt.date(2026, 3, 2)
T0 = clock.to_ms(dt.datetime(2026, 2, 1, tzinfo=dt.timezone.utc))
HEADER = "customer_id,avg_basket_usd,days_since_last_order,sessions_30d,has_support_ticket_90d,refunds_90d\n"
# The night's account rows, as the nightly export writes them from PROFILES below: d_0001 with its
# member's sessions and refunds added; d_0002 without its minted member, which moved to d_0005's plan;
# d_0003, whose owner has no values of its own (its basket and recency by policy), with its member's
# counts; d_0005 with the member that moved in.
ROWS = {
    "d_0001": "d_0001,40.00,3,14,1,3\n",        # refunds and a ticket: call
    "d_0002": "d_0002,41.50,180,2,0,0\n",       # browsing, no order: lapsing, gone quiet
    "d_0003": "d_0003,41.50,180,6,0,0\n",       # likewise, on its member's sessions
    "d_0005": "d_0005,95.20,12,5,0,0\n",        # a big basket
}
PROFILES = {
    "d_0001": profile(basket=4000.0, days=3, sessions=10, tickets=1, refunds=1),
    "d_0001:2": profile(basket=2500.0, days=8, sessions=4, refunds=2),
    "d_0002": profile(days=400, sessions=2, refunds=0),
    "d_0002:3": profile(basket=3000.0, days=20, sessions=1, refunds=0),
    "d_0003:2": profile(basket=1200.0, days=1, sessions=6, refunds=0),
    "d_0005": profile(basket=9520.0, days=12, sessions=4, refunds=0),
    "c_990001": profile(basket=100.0, days=1, sessions=1, refunds=7),
}


@pytest.fixture()
def cfg(tmp_path, monkeypatch):
    monkeypatch.setenv("FEATURELY_HOME", str(tmp_path))
    monkeypatch.setenv("FEATURELY_NOW", "2026-03-02T06:00:00Z")
    return config.load()


@pytest.fixture()
def export(cfg):
    path = cfg.exports_dir / "customer_features_20260302.csv"
    path.parent.mkdir(parents=True)
    path.write_text(HEADER + "".join(ROWS.values()))
    return path


def directory():
    return Directory([Change("e000000000001", MOVED, "d_0002:3", "d_0005", T0, landed_ms=T0 + 60_000)])


def build(cfg):
    return {c["customer_id"]: c for c in care_card.build(cfg, DAY, client=FakeClient(PROFILES), directory=directory())}


def test_the_card_config_agrees_with_its_spec_and_pack():
    conf = card_module.config()
    spec = spec_module.load(config.REPO, conf.spec)
    pack = models.load(config.REPO, conf.pack)
    card_module.check(conf, spec, pack)
    assert spec_module.undeclared(spec, care_card.CONSUMER, FakeClient({}).registry) == []


def test_one_card_per_account(cfg, export):
    cards = build(cfg)
    assert list(cards) == ["d_0001", "d_0002", "d_0003", "d_0005"]
    assert cards["d_0001"] == {"customer_id": "d_0001", "profiles_on_plan": 2, "refunds_90d": 3, "sessions_30d": 14,
                               "has_support_ticket_90d": 1, "avg_basket_usd": 40.0, "days_since_last_order": 3,
                               "action": "call", "talking_points": ["refunds_on_the_plan", "open_ticket_and_refund"]}
    assert cards["d_0002"]["action"] == "note"
    assert cards["d_0002"]["talking_points"] == ["lapsing", "gone_quiet"]
    assert cards["d_0003"]["sessions_30d"] == 6 and cards["d_0003"]["avg_basket_usd"] == 41.5
    assert (cards["d_0005"]["action"], cards["d_0005"]["talking_points"]) == ("note", ["big_basket"])
    assert cards["d_0005"]["sessions_30d"] == 5


def test_the_plan_count_follows_the_directory(cfg, export):
    cards = build(cfg)
    assert cards["d_0002"]["profiles_on_plan"] == 1          # its minted member moved to d_0005's plan
    assert cards["d_0005"]["profiles_on_plan"] == 2
    assert cards["d_0003"]["profiles_on_plan"] == 2          # its owner, and the member with features
    assert not any("c_99" in json.dumps(c) for c in cards.values())


def test_a_card_names_no_member(cfg, export):
    text = json.dumps(list(build(cfg).values()))
    assert "d_0001:2" not in text and "d_0002:3" not in text


def test_calls_most_talking_points_first(cfg, export):
    cards = list(build(cfg).values())
    assert [c["customer_id"] for c in card_module.calls(cards)] == ["d_0001"]


def test_without_its_input_there_is_no_card(cfg):
    with pytest.raises(sources.SourceError, match="customer_features_20260302.csv for 2026-03-02"):
        care_card.build(cfg, DAY, client=FakeClient(PROFILES), directory=directory())


def test_the_command(cfg, export, monkeypatch, capsys):
    monkeypatch.setattr(care_card, "FeatureClient", lambda cfg: FakeClient(PROFILES))
    monkeypatch.setattr("featurely.sdk.FeatureClient", lambda cfg: FakeClient(PROFILES))
    monkeypatch.setattr(care_card.entities, "load", lambda cfg: directory())
    assert care_card.main(["--date", "2026-03-02"]) == 0
    out = cfg.home / "reports" / "care_card" / "20260302.jsonl"
    lines = [json.loads(line) for line in out.read_text().splitlines()]
    assert [line["customer_id"] for line in lines] == ["d_0001", "d_0002", "d_0003", "d_0005"]
    capsys.readouterr()
    assert care_card.main(["--date", "2026-03-02", "--account", "d_0005"]) == 0
    assert json.loads(capsys.readouterr().out)["talking_points"] == ["big_basket"]
    assert care_card.main(["--date", "2026-03-02", "--account", "d_0001:2"]) == 1
    assert "a member's card is its owner's" in capsys.readouterr().err
    assert care_card.main(["--date", "2026-03-02", "--calls"]) == 0
    assert capsys.readouterr().out.startswith("d_0001  refunds_on_the_plan")


def test_the_command_without_the_nights_input(cfg, export, monkeypatch, capsys):
    monkeypatch.setattr(care_card, "FeatureClient", lambda cfg: FakeClient(PROFILES))
    assert care_card.main(["--date", "2026-03-03"]) == 1
    assert "customer_features_20260303.csv" in capsys.readouterr().err


def test_two_nights_of_cards_diff_whole(cfg, export):
    from featurely.scoring import compare
    before = list(build(cfg).values())
    after = [dict(c) for c in before]
    after[3]["avg_basket_usd"] = 79.0
    result = compare.diff_records(before, after)
    assert result.id_column == "customer_id"
    assert [key for key, _, _ in result.changed] == ["d_0005"] and result.same == 3
