"""inventory: the asset register's rows, summaries, formats and exit codes."""

from __future__ import annotations

import csv
import io
import json

import inventory
import statekit
from planectl import backend
from planectl import stacks as stacks_mod


def run(repo, capsys, *argv):
    code = inventory.main(list(argv), repo=repo)
    out = capsys.readouterr()
    return code, out.out, out.err


def test_text_lists_objects_with_their_owner(repo, state_dir, capsys):
    code, out, _ = run(repo, capsys, "--state-dir", str(state_dir), "--env", "dev")
    assert code == 0
    assert "tp-dev-orders-orders" in out
    line = [ln for ln in out.splitlines() if "tp-dev-orders-counters" in ln][0]
    assert line.split()[:5] == ["dev", "orders", "team-orders", "1", "table"]
    assert out.rstrip().endswith("inventory: 3 state object(s), 19 object(s), 0 refused")


def test_parts_of_objects_are_counted_with_them_unless_asked(repo, state_dir, capsys):
    _, out, _ = run(repo, capsys, "--state-dir", str(state_dir), "--stack", "dev/orders")
    assert "aws_s3_bucket_versioning" not in out and "aws_sqs_queue_policy" not in out
    _, out, _ = run(repo, capsys, "--state-dir", str(state_dir), "--stack", "dev/orders", "--every-type")
    assert "aws_s3_bucket_versioning" in out and "aws_sqs_queue_policy" in out


def test_subscriptions_are_named_by_topic_and_endpoint(repo, state_dir, capsys):
    _, out, _ = run(repo, capsys, "--state-dir", str(state_dir), "--stack", "prod/orders")
    assert "tp-prod-orders-placed -> tp-prod-orders-events" in out
    assert ":5f1c" not in out


def test_no_dropped_value_reaches_any_format(repo, state_dir, capsys):
    for fmt in ("text", "csv", "json"):
        _, out, _ = run(repo, capsys, "--state-dir", str(state_dir), "--format", fmt, "--every-type")
        for value in statekit.UNSEEN:
            assert value not in out, (fmt, value)


def test_summary_by_owner(repo, state_dir, capsys):
    _, out, _ = run(repo, capsys, "--state-dir", str(state_dir), "--summary", "owner")
    header, *rows = [ln for ln in out.splitlines() if ln.strip()][:4]
    assert header.split()[0] == "owner" and header.split()[-1] == "total"
    logistics = [r for r in rows if r.startswith("team-logistics")][0]
    assert logistics.split()[-1] == "8"           # per environment: role, 2 policies, log group


def test_summary_counts_in_json(repo, state_dir, capsys):
    _, out, _ = run(repo, capsys, "--state-dir", str(state_dir), "--format", "json", "--summary", "kind")
    doc = json.loads(out)
    assert doc["summary"]["counts"]["table"] == {"table": 4}
    assert doc["summary"]["counts"]["role"] == {"role": 6}
    assert {o["key"] for o in doc["state_objects"]} >= {"prod/orders/terraform.tfstate"}


def test_csv_has_one_row_per_object(repo, state_dir, capsys):
    _, out, _ = run(repo, capsys, "--state-dir", str(state_dir), "--format", "csv", "--env", "prod")
    rows = list(csv.DictReader(io.StringIO(out)))
    assert len(rows) == 19
    assert set(rows[0]) == set(inventory.COLUMNS)
    assert {r["state_key"] for r in rows} == {"prod/platform/terraform.tfstate", "prod/orders/terraform.tfstate",
                                              "prod/shipping/terraform.tfstate"}


def test_a_stack_not_applied_yet(repo, state_dir, capsys):
    (state_dir / "prod" / "shipping" / "terraform.tfstate").unlink()
    code, out, _ = run(repo, capsys, "--state-dir", str(state_dir), "--env", "prod")
    assert code == 0
    assert "no state: prod/shipping/terraform.tfstate (prod/shipping not applied yet)" in out


def test_shared_state_objects_are_listed_once(repo, state_dir, capsys, monkeypatch):
    real = backend.state_key
    monkeypatch.setattr(backend, "state_key",
                        lambda s: "dev/shipping/terraform.tfstate" if s.service == "shipping" else real(s))
    _, out, _ = run(repo, capsys, "--state-dir", str(state_dir))
    assert "shared state: dev/shipping/terraform.tfstate is used by dev/shipping and prod/shipping" in out
    assert "tp-dev-shipping-labeler" in out and "prod/shipping" not in out.split("shared state")[0]


def test_refused_stacks_fail_the_report(repo, state_dir, capsys, monkeypatch):
    real = backend.state_key

    def guard(stack):
        if stack.name == "dev/shipping":
            raise stacks_mod.StackError("state_key refused")
        return real(stack)

    monkeypatch.setattr(backend, "state_key", guard)
    code, out, _ = run(repo, capsys, "--state-dir", str(state_dir), "--env", "dev")
    assert code == 1
    assert "refused: dev/shipping: state_key refused" in out
    assert "tp-dev-shipping-labeler" not in out


def test_out_writes_outside_the_repository_only(repo, state_dir, outside, capsys):
    code, out, err = run(repo, capsys, "--state-dir", str(state_dir), "--out", str(outside / "assets.txt"))
    assert code == 0 and out == "" and "report written to" in err
    assert "tp-prod-orders-orders" in (outside / "assets.txt").read_text()
    code, _, err = run(repo, capsys, "--state-dir", str(state_dir), "--out", str(repo / "assets.txt"))
    assert code == 1 and "inside the repository" in err
    assert not (repo / "assets.txt").exists()


def test_missing_state_dir(repo, tmp_path, capsys):
    code, _, err = run(repo, capsys, "--state-dir", str(tmp_path / "nope"))
    assert code == 1 and "no such directory" in err
