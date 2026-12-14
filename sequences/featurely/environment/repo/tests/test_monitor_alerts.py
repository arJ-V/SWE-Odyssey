"""Rules into alerts, the saved history, the parity trend, the engine and the plugin command (ADR 0009)."""

import dataclasses
import datetime as dt
import json
from pathlib import Path

import pytest
import yaml

from featurely import config, registry
from featurely.monitor import alerts, cli, context, engine, history, metrics, parity, spec
from featurely.monitor.metrics import Measurement
from monitor_fakes import SESSIONS, ZONES, FakeRedis, add_run, day, ids, load_online

REPO = Path(__file__).resolve().parents[1]
RULES = {
    "late": {"check": "freshness", "metric": "run_age_hours", "when": "> 30", "severity": "ticket",
             "summary": "{ref} is {value} h old"},
    "gone": {"check": "freshness", "metric": "run_in_force", "when": "< 1", "severity": "page"},
    "stuck": {"check": "counters", "metric": "lines_behind", "when": "> 0", "severity": "page", "for": 3,
              "owner": "platform"},
    "format": {"check": "counters", "metric": "key_format_off", "when": "> 0", "severity": "page"},
}


@pytest.fixture()
def cfg(tmp_path, monkeypatch):
    monkeypatch.setenv("FEATURELY_HOME", str(tmp_path))
    monkeypatch.setenv("FEATURELY_LANDING", str(tmp_path / "landing"))
    monkeypatch.setenv("FEATURELY_NOW", "2026-01-10T06:00:00Z")
    cfg = config.load()
    cfg._redis = FakeRedis()
    return cfg


def _ctx(cfg, past=None, **sections):
    return context.make(cfg, at=day(10, 6), spec=spec.parse({"rules": RULES, **sections}),
                        past=past or history.History([]))


def _saved(at, measurements):
    return history.SavedRun(at=at, measurements=tuple(measurements), alerts=())


# --- rules into alerts ---------------------------------------------------------------------------------

def test_a_rule_fires_routed_to_the_features_owner_naming_its_readers(cfg):
    fired = alerts.evaluate(_ctx(cfg), [Measurement("freshness", "run_age_hours", SESSIONS, 31.5),
                                        Measurement("freshness", "run_in_force", SESSIONS, 1)])
    assert len(fired) == 1
    alert = fired[0]
    owner = registry.load().version(SESSIONS).owner
    assert (alert.rule, alert.severity, alert.owner, alert.route) == ("late", "ticket", owner, f"queue:{owner}")
    assert alert.summary == f"{SESSIONS} is 31.5 h old"
    assert set(alert.readers) == {name for name, item in registry.load().consumers.items()
                                  if SESSIONS in ((item or {}).get("reads") or [])}
    assert alert.line().startswith("ALERT    ticket late")


def test_nothing_fires_on_what_was_not_measured(cfg):
    assert alerts.evaluate(_ctx(cfg), [metrics.missing("freshness", "run_age_hours", SESSIONS, "no run")]) == []


def test_store_alerts_go_to_the_platform(cfg):
    fired = alerts.evaluate(_ctx(cfg), [Measurement("counters", "key_format_off", None, 1)])
    assert fired[0].owner == "platform" and fired[0].route == "pager:platform" and fired[0].readers == ()


def test_for_n_needs_the_last_runs_to_hold_too(cfg):
    now = Measurement("counters", "lines_behind", ZONES, 4)
    earlier = [_saved(day(10, 6) - dt.timedelta(hours=h), [Measurement("counters", "lines_behind", ZONES, v)])
               for h, v in ((72, 0), (48, 2), (24, 3))]
    assert alerts.evaluate(_ctx(cfg, history.History(earlier[:2])), [now]) == []
    fired = alerts.evaluate(_ctx(cfg, history.History(earlier)), [now])
    assert fired and fired[0].streak == 3 and "[3 runs]" in fired[0].line()
    later = _saved(day(11), [Measurement("counters", "lines_behind", ZONES, 9)])
    assert alerts.evaluate(_ctx(cfg, history.History(earlier[:2] + [later])), [now]) == [], \
        "a run after the moment measured is not history"


def test_a_silenced_alert_is_reported_not_routed(cfg):
    ctx = _ctx(cfg, silences=[{"rule": "late", "ref": SESSIONS, "until": "2026-01-11T00:00:00Z", "by": "growth-ml",
                               "reason": "backfill"}])
    fired = alerts.evaluate(ctx, [Measurement("freshness", "run_age_hours", SESSIONS, 40.0),
                                  Measurement("freshness", "run_in_force", "customer_refunds_90d@1", 0)])
    assert [a.rule for a in fired] == ["gone", "late"], "live alerts first, the worst first"
    assert fired[1].silenced["by"] == "growth-ml" and fired[1].route is None
    assert fired[1].line().startswith("SILENCED")
    assert alerts.worst(fired) == "page" and alerts.worst(fired[1:]) is None


def test_overrides_apply_per_version(cfg):
    ctx = _ctx(cfg, overrides={SESSIONS: {"late": {"when": "> 40", "severity": "page"}}})
    measured = [Measurement("freshness", "run_age_hours", SESSIONS, 35.0),
                Measurement("freshness", "run_age_hours", "customer_refunds_90d@1", 35.0)]
    fired = alerts.evaluate(ctx, measured)
    assert [(a.ref, a.severity) for a in fired] == [("customer_refunds_90d@1", "ticket")]


# --- history ---------------------------------------------------------------------------------------------

def _report(at, value):
    return engine.Report(at=at, checks=("freshness",), refs=(SESSIONS,),
                         measurements=[Measurement("freshness", "run_age_hours", SESSIONS, value, "x")],
                         alerts=[], errors={}, seconds={})


def test_saved_runs_read_back(cfg):
    for n, value in ((8, 6.0), (9, 31.0)):
        history.save(cfg, _report(day(n, 3, 30), value))
    saved = history.load(cfg)
    assert len(saved) == 2 and saved.latest().at == day(9, 3, 30)
    assert saved.series(("freshness", "run_age_hours", SESSIONS), day(10)) == [(day(8, 3, 30), 6.0), (day(9, 3, 30), 31.0)]
    assert saved.series(("freshness", "run_age_hours", SESSIONS), day(9)) == [(day(8, 3, 30), 6.0)]
    assert (cfg.home / "monitor" / "reports" / "20260109T033000Z.json").is_file()


def test_a_torn_line_costs_one_run(cfg, capsys):
    history.save(cfg, _report(day(8, 3, 30), 6.0))
    with open(history.history_path(cfg), "a", encoding="utf-8") as handle:
        handle.write('{"at": "2026-01-09T03:30:00Z", "measu')
    assert len(history.load(cfg)) == 1 and "skipped" in capsys.readouterr().out


def test_saved_runs_name_no_customer(cfg):
    add_run(cfg, SESSIONS, day(10), {e: 1 for e in ids(1, 5)})
    load_online(cfg.redis(), SESSIONS, day(10), {e: 1 for e in ids(1, 3)})
    found = engine.run(cfg, at=day(10, 6), checks=["freshness", "online", "nulls"], refs=[SESSIONS],
                       spec=spec.parse({}))
    history.save(cfg, found)
    text = history.history_path(cfg).read_text() + history.report_path(cfg, found.at).read_text()
    assert "d_000" not in text and found.value("online", "not_loaded", SESSIONS) == 2


# --- parity ------------------------------------------------------------------------------------------------

@dataclasses.dataclass
class FakeParity:
    checked: int
    mismatched: int
    lines: list


def _runner(checked, mismatched, skip=False):
    def run(cfg, at, sample, refs):
        lines = [f"SKIP {refs[0]}: no offline definition"] if skip else []
        return FakeParity(0 if skip else checked, mismatched, lines)
    return run


def test_parity_rate_and_trend(cfg):
    past = history.History([_saved(day(n, 3), [Measurement("parity", "mismatch_rate", SESSIONS, v)])
                            for n, v in ((7, 0.0), (8, 0.01), (9, 0.005))])
    ctx = context.make(cfg, at=day(10, 6), refs=[SESSIONS], spec=spec.parse({}), past=past,
                       options={"parity_runner": _runner(200, 6)})
    found = {m.metric: m for m in parity.measure(ctx)}
    assert found["mismatch_rate"].value == 0.03 and found["mismatch_rate"].note == "6 of 200 checked"
    assert found["mismatch_rate_change"].value == pytest.approx(0.025)


def test_parity_skips_and_no_history(cfg):
    ctx = context.make(cfg, at=day(10, 6), refs=[SESSIONS, ZONES], spec=spec.parse({}), past=history.History([]),
                       options={"parity_runner": _runner(200, 0)})
    found = {(m.ref, m.metric): m for m in parity.measure(ctx)}
    assert found[(SESSIONS, "mismatch_rate")].value == 0.0
    assert found[(SESSIONS, "mismatch_rate_change")].value is None
    ctx.options["parity_runner"] = _runner(0, 0, skip=True)
    skipped = {(m.ref, m.metric): m for m in parity.measure(ctx)}
    assert skipped[(ZONES, "mismatch_rate")].note == "no offline definition"


# --- the engine and the command ------------------------------------------------------------------------------

def test_a_failing_check_does_not_stop_the_others(cfg):
    add_run(cfg, SESSIONS, day(10), {e: 1 for e in ids(1, 5)})

    class Broken(FakeRedis):
        def scan_iter(self, match=None, count=None):
            raise ConnectionError("the online store does not answer")
        get = scan_iter

    cfg._redis = Broken()
    found = engine.run(cfg, at=day(10, 6), checks=["freshness", "online", "counters"], refs=[SESSIONS],
                       spec=spec.parse({"rules": RULES}))
    assert set(found.errors) == {"online", "counters"} and "does not answer" in found.errors["online"]
    assert found.value("freshness", "run_in_force", SESSIONS) == 1
    assert any(line.startswith("ERROR    online") for line in found.lines())


def test_checks_run_in_the_catalogues_order_and_unknown_ones_are_refused(cfg):
    assert engine.checks_to_run(spec.parse({}), ["nulls", "freshness"]) == ("freshness", "nulls")
    assert engine.checks_to_run(spec.parse({"checks": ["drift"]}), None) == ("drift",)
    with pytest.raises(Exception, match="no check speed"):
        engine.checks_to_run(spec.parse({}), ["speed"])


def test_report_text_and_json(cfg):
    add_run(cfg, SESSIONS, day(9), {e: 1 for e in ids(1, 5)})
    found = engine.run(cfg, at=day(10, 7), checks=["freshness"], refs=[SESSIONS], spec=spec.parse({"rules": RULES}))
    assert [a.rule for a in found.alerts] == ["late"] and found.worst == "ticket"
    lines = found.lines(notes=True)
    assert lines[0].startswith("monitor at 2026-01-10T07:00:00Z: 1 check(s), 1 version(s)")
    assert any(line.strip().startswith(SESSIONS) for line in lines)
    data = json.loads(json.dumps(found.as_dict()))
    assert data["worst"] == "ticket" and data["alerts"][0]["rule"] == "late"


def test_the_command(cfg, capsys, monkeypatch):
    add_run(cfg, SESSIONS, day(9), {e: 1 for e in ids(1, 5)})
    monkeypatch.setenv("FEATURELY_NOW", "2026-01-10T07:00:00Z")
    monkeypatch.setattr(spec, "load", lambda repo: spec.parse({"rules": RULES}))
    assert cli.main(["run", "--check", "freshness", "--ref", SESSIONS]) == 0
    assert "ALERT    ticket late" in capsys.readouterr().out
    assert cli.main(["run", "--check", "freshness", "--ref", SESSIONS, "--fail-on", "ticket"]) == 1
    assert cli.main(["run", "--check", "freshness", "--ref", SESSIONS, "--fail-on", "page"]) == 0
    with pytest.raises(Exception, match="whole runs"):
        cli.main(["run", "--check", "freshness", "--save"])
    capsys.readouterr()
    assert cli.main(["metrics"]) == 0 and "ttl_headroom_hours" in capsys.readouterr().out
    assert cli.main(["rules", "--ref", SESSIONS]) == 0
    assert "late" in capsys.readouterr().out
    assert cli.main(["last"]) == 0 and "no saved run" in capsys.readouterr().out


def test_the_plugin_and_the_job_are_declared():
    commands = yaml.safe_load((REPO / "deploy" / "commands.yaml").read_text())["commands"]
    assert commands["monitor"]["entry"] == "featurely/monitor/cli.py:main"
    jobs = {job["name"]: job for job in yaml.safe_load((REPO / "deploy" / "schedule.yaml").read_text())["jobs"]}
    assert jobs["monitor-nightly"]["run"].startswith("bin/featctl monitor run --save")
