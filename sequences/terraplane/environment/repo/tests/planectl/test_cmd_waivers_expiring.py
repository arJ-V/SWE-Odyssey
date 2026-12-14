"""planectl waivers expiring (planectl/commands/waivers_expiring.py), judged on a fixed day."""

from __future__ import annotations

import datetime
import json

import pytest

from planectl_testkit import Args
from planectl.commands import common, waivers_expiring as we

TODAY = "2026-12-01"


def args(**extra):
    base = {"within": 30, "today": TODAY, "plan_json_dir": None, "json": False, "json_out": None}
    return Args(**(base | extra))


def plan(*changes):
    return {"format_version": "1.2", "resource_changes": [
        {"address": address, "mode": "managed", "type": address.split(".")[-2], "name": address.split(".")[-1],
         "change": {"actions": actions}} for address, actions in changes]}


def judged(repo, within=30):
    waivers = {w.id: w for w in we.load(repo)}
    for w in waivers.values():
        we.judge(w, datetime.date.fromisoformat(TODAY), within)
    return waivers


def test_parse_date():
    assert we.parse_date("2027-01-31") == datetime.date(2027, 1, 31)
    assert we.parse_date(datetime.date(2027, 1, 31)) == datetime.date(2027, 1, 31)
    assert we.parse_date(datetime.datetime(2027, 1, 31, 8, 0)) == datetime.date(2027, 1, 31)
    assert we.parse_date("end of the quarter") is None


def test_load_reads_every_field(repo):
    first = we.load(repo)[0]
    assert (first.id, first.stack, first.file) == ("W-0101", "prod/orders", "waivers/prod/orders.yaml")
    assert first.addresses == ["module.events.aws_sqs_queue.this", "module.events.aws_sqs_queue.dlq"]
    assert first.actions == ["delete", "create"]
    assert first.expires == "2026-12-20"           # YAML reads it as a date; kept as text
    assert first.approved_by.startswith("team-orders")


def test_statuses(repo):
    waivers = judged(repo)
    assert {i: (w.status, w.days_left) for i, w in waivers.items()} == {
        "W-0101": ("expiring", 19), "W-0102": ("expired", -16), "W-0103": ("no expiry date", None),
        "W-0104": ("unreadable date", None), "W-0105": ("current", 90)}


def test_within_moves_the_line(repo):
    assert judged(repo, within=90)["W-0105"].status == "expiring"
    assert judged(repo, within=10)["W-0101"].status == "current"
    assert judged(repo, within=0)["W-0102"].status == "expired"


def test_use_against_a_plan():
    waiver = we.Waiver("W-1", "f", "prod/x", ["a.b.c", "a.b.d"], ["delete", "create"], "", "", None)
    we.judge_use(waiver, plan(("a.b.c", ["delete", "create"]), ("a.b.d", ["delete", "create"])))
    assert waiver.use == "in use" and waiver.matched == ["a.b.c", "a.b.d"]
    we.judge_use(waiver, plan(("a.b.c", ["delete", "create"]), ("a.b.d", ["update"])))
    assert waiver.use == "partly in use" and waiver.matched == ["a.b.c"]
    we.judge_use(waiver, plan(("a.b.c", ["no-op"])))
    assert waiver.use == "unused" and waiver.matched == []
    we.judge_use(waiver, None)
    assert waiver.use == "no plan"


def test_run_orders_by_urgency_and_fails_on_expired(repo, capsys):
    assert we.run(args(), repo) == 1
    out = capsys.readouterr()
    lines = out.out.splitlines()
    assert [line.split()[0] for line in lines] == ["W-0102", "W-0104", "W-0101", "W-0105", "W-0103"]
    assert "expired 2026-11-15 (16 day(s) ago)" in lines[0]
    assert "expiring 2026-12-20 (in 19 day(s))" in lines[2]
    assert "no expiry date" in lines[4]
    assert ("waivers expiring: 5 waiver(s): 1 expired, 1 expiring within 30 day(s), 1 without an expiry date, "
            "1 with an unreadable date") in out.err


def test_run_without_expired_waivers_passes(repo, capsys):
    path = repo / "waivers" / "prod" / "orders.yaml"
    path.write_text(path.read_text().replace("expires: 2026-11-15", "expires: 2027-11-15"))
    assert we.run(args(), repo) == 0


def test_run_with_plans(repo, outside, capsys):
    plans = outside / "plans"
    plans.mkdir()
    (plans / "prod-orders.json").write_text(json.dumps(plan(
        ("module.events.aws_sqs_queue.this", ["delete", "create"]), ("module.events.aws_sqs_queue.dlq", ["delete", "create"]),
        ("module.orders.aws_dynamodb_table.this", ["no-op"]))))
    we.run(args(plan_json_dir=str(plans)), repo)
    out = capsys.readouterr()
    rows = {line.split()[0]: line for line in out.out.splitlines()}
    assert rows["W-0101"].endswith("in use: 2 of 2")
    assert rows["W-0102"].endswith("unused")
    assert rows["W-0103"].endswith("unused")             # the plan replaces the queue; W-0103 waives an update
    assert rows["W-0105"].endswith("in use: 1 of 1")
    assert "; 3 unused by the current plans" in out.err


def test_run_with_plans_missing_for_a_stack(repo, outside, capsys):
    we.run(args(plan_json_dir=str(outside)), repo)
    assert all(line.endswith("no plan") for line in capsys.readouterr().out.splitlines())


def test_bad_arguments(repo, outside):
    with pytest.raises(common.CommandError, match="not a date"):
        we.run(args(today="tomorrow"), repo)
    with pytest.raises(common.CommandError, match="0 or more"):
        we.run(args(within=-1), repo)
    with pytest.raises(common.CommandError, match="not a directory"):
        we.run(args(plan_json_dir=str(outside / "nope")), repo)
    (outside / "prod-orders.json").write_text("{not json")
    with pytest.raises(common.CommandError, match="not plan JSON"):
        we.run(args(plan_json_dir=str(outside)), repo)


def test_json(repo, outside, capsys):
    target = outside / "w.json"
    we.run(args(json=True, json_out=str(target)), repo)
    printed = json.loads(capsys.readouterr().out)
    assert printed == json.loads(target.read_text())
    assert printed["today"] == TODAY and [w["id"] for w in printed["waivers"]][0] == "W-0102"


def test_files_the_gate_refuses_are_skipped(repo):
    (repo / "waivers" / "prod" / "broken.yaml").write_text("waivers: [\n")
    (repo / "waivers" / "prod" / "empty.yaml").write_text("# nothing\n")
    assert [w.id for w in we.load(repo)] == ["W-0101", "W-0102", "W-0103", "W-0104", "W-0105"]


def test_no_waivers_directory(repo, capsys):
    import shutil
    shutil.rmtree(repo / "waivers")
    assert we.run(args(), repo) == 0
    assert "0 waiver(s)" in capsys.readouterr().err
