"""deploy/monitors.yaml (ADR 0009): its shape, the rules as they apply to each version, overrides,
silences and routes; and the file in the repository against the registry and the catalogue."""

import datetime as dt

import pytest

from featurely import registry
from featurely.monitor import lockfile, metrics, spec
from featurely.monitor.spec import SpecError

UTC = dt.timezone.utc
AT = dt.datetime(2026, 1, 10, 6, tzinfo=UTC)


def _spec(**sections):
    base = {"rules": {"late": {"check": "freshness", "metric": "run_age_hours", "when": "> 30",
                               "severity": "ticket", "summary": "{ref} is {value} h old"},
                      "stalled": {"check": "counters", "metric": "oldest_waiting_minutes", "when": ">= 15",
                                  "severity": "page"},
                      "format": {"check": "counters", "metric": "key_format_off", "when": "> 0",
                                 "severity": "page"}}}
    base.update(sections)
    return spec.parse(base)


def test_the_repositorys_file_fits_the_registry_and_the_catalogue():
    found = spec.load(registry.load().repo)
    assert found.rules, "deploy/monitors.yaml has rules"
    for rule in found.rules.values():
        assert metrics.metric(rule.check, rule.metric) is not None, rule.name
    assert spec.problems(found, registry.load(), AT) == []


def test_every_online_version_has_rules_and_a_slot_in_the_lock():
    found = spec.load(registry.load().repo)
    lock = lockfile.load(registry.load().repo)
    for version in registry.load().online():
        assert found.rules_for(version.ref, version.mode), version.ref
        assert lock.slot(version.ref) is not None, version.ref
    assert found.rules_for(None, None), "store-wide rules (the key format)"


def test_conditions():
    assert spec.Condition.parse("> 30", "x").holds(30.5)
    assert not spec.Condition.parse("> 30", "x").holds(30)
    assert spec.Condition.parse(">= 0.25", "x").holds(0.25)
    assert spec.Condition.parse("< -0.3", "x").holds(-0.5)
    assert spec.Condition.parse("== 0", "x").holds(0)
    assert not spec.Condition.parse("!= 0", "x").holds(None), "a rule never fires on what was not measured"
    assert str(spec.Condition.parse(">  1.50", "x")) == "> 1.5"
    for bad in ("30", "> thirty", "=> 3", ">"):
        with pytest.raises(SpecError, match="op"):
            spec.Condition.parse(bad, "rules.x")


def test_rules_apply_by_the_versions_mode():
    found = _spec()
    batch = [r.name for r in found.rules_for("customer_sessions_30d@1", "batch")]
    streaming = [r.name for r in found.rules_for("zone_orders_today@1", "streaming")]
    store = [r.name for r in found.rules_for(None, None)]
    assert batch == ["late"] and streaming == ["stalled"] and store == ["format"]


def test_overrides_change_one_version_only():
    found = _spec(overrides={"customer_days_since_last_order@2": {"late": {"when": "> 33", "owner": "platform"}},
                             "customer_sessions_30d@1": {"late": "off"}})
    days = found.rules_for("customer_days_since_last_order@2", "batch")[0]
    assert str(days.when) == "> 33" and days.owner == "platform" and days.severity == "ticket"
    assert found.rules_for("customer_sessions_30d@1", "batch") == []
    assert str(found.rules_for("customer_refunds_90d@1", "batch")[0].when) == "> 30"


@pytest.mark.parametrize("rules, message", [
    ({"x": {"check": "freshness", "metric": "nope", "when": "> 1", "severity": "page"}}, "no metric 'nope'"),
    ({"x": {"check": "speed", "metric": "run_age_hours", "when": "> 1", "severity": "page"}}, "no check 'speed'"),
    ({"x": {"check": "freshness", "metric": "run_age_hours", "when": "> 1", "severity": "urgent"}}, "severity"),
    ({"x": {"check": "freshness", "metric": "run_age_hours", "when": "> 1"}}, "needs severity"),
    ({"x": {"check": "freshness", "metric": "run_age_hours", "when": "> 1", "severity": "page", "for": 0}}, "for"),
    ({"x": {"check": "freshness", "metric": "run_age_hours", "when": "> 1", "severity": "page", "colour": 1}},
     "unknown key"),
    ({"Bad_Name": {"check": "freshness", "metric": "run_age_hours", "when": "> 1", "severity": "page"}}, "rule name"),
])
def test_rules_that_cannot_work_are_refused(rules, message):
    with pytest.raises(SpecError, match=message):
        spec.parse({"rules": rules})


def test_overrides_and_settings_that_cannot_work_are_refused():
    with pytest.raises(SpecError, match="no rule 'missing'"):
        _spec(overrides={"customer_sessions_30d@1": {"missing": "off"}})
    with pytest.raises(SpecError, match="sets when, severity, for or owner"):
        _spec(overrides={"customer_sessions_30d@1": {"late": {"colour": "red"}}})
    with pytest.raises(SpecError, match="positive whole number"):
        _spec(settings={"history_days": 0})
    with pytest.raises(SpecError, match="unknown setting"):
        _spec(settings={"drift": {"bins": 10, "buckets": 3}})
    with pytest.raises(SpecError, match="unknown section"):
        _spec(alerts=[])


def test_settings_default_and_merge():
    found = _spec(settings={"drift": {"bins": 5}})
    assert found.drift("bins") == 5 and found.drift("min_rows") == 200 and found.history_days == 14


def test_silences_end_and_are_owned():
    found = _spec(silences=[{"rule": "late", "ref": "customer_sessions_30d@1", "until": "2026-01-12T00:00:00Z",
                             "by": "growth-ml", "reason": "backfill   of the sessions source"}])
    silence = found.silence_for("late", "customer_sessions_30d@1", AT)
    assert silence.by == "growth-ml" and silence.reason == "backfill of the sessions source"
    assert found.silence_for("late", "customer_refunds_90d@1", AT) is None
    assert found.silence_for("late", "customer_sessions_30d@1", dt.datetime(2026, 1, 12, tzinfo=UTC)) is None
    for missing in ("until", "by", "reason"):
        item = {"rule": "late", "until": "2026-01-12T00:00:00Z", "by": "x", "reason": "y"}
        del item[missing]
        with pytest.raises(SpecError, match=missing):
            _spec(silences=[item])
    with pytest.raises(SpecError, match="no rule"):
        _spec(silences=[{"rule": "other", "until": "2026-01-12T00:00:00Z", "by": "x", "reason": "y"}])


def test_problems_name_what_does_not_fit_the_registry():
    found = _spec(overrides={"customer_sessions_30d@9": {"late": "off"},
                             "zone_orders_today@1": {"late": {"when": "> 1"}}},
                  silences=[{"rule": "late", "until": "2026-01-01T00:00:00Z", "by": "x", "reason": "y"}])
    found_problems = spec.problems(found, registry.load(), AT)
    assert any("customer_sessions_30d@9: not a version served online" in p for p in found_problems)
    assert any("does not apply to a streaming version" in p for p in found_problems)
    assert any("ended 2026-01-01T00:00:00Z" in p for p in found_problems)


def test_routes_and_summaries():
    found = _spec(routes={"page": "oncall:{owner}"})
    assert found.route("page", "risk") == "oncall:risk" and found.route("ticket", "risk") == "queue:risk"
    late = found.rules["late"]
    assert late.describe("customer_sessions_30d@1", 31.25) == "customer_sessions_30d@1 is 31.25 h old"
    assert found.rules["stalled"].describe(None, None) == "oldest_waiting_minutes >= 15"
