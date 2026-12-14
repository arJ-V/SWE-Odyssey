"""Tests of trace_metrics.py on a tiny synthetic jobs directory (no Docker, no network).

    uv run --python 3.12 python -m pytest -q scripts/analysis/test_trace_metrics.py
"""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))

import trace_metrics as tm  # noqa: E402

T0 = "2026-12-05T10:00:00.000Z"


def at(seconds: int) -> str:
    return f"2026-12-05T10:{seconds // 60:02d}:{seconds % 60:02d}.000Z"


def call(t: int, name: str, args: dict, output: str, prompt: int) -> dict:
    return {"source": "agent", "timestamp": at(t), "message": "",
            "metrics": {"prompt_tokens": prompt, "completion_tokens": 100},
            "tool_calls": [{"tool_call_id": f"c{t}", "function_name": name, "arguments": args}],
            "observation": {"results": [{"source_call_id": f"c{t}", "content": output}]}}


TRAJECTORY = {"schema_version": "ATIF-v1.2", "agent": {"name": "claude-code"}, "steps": [
    {"source": "system", "timestamp": T0, "message": "system prompt"},
    {"source": "user", "timestamp": T0, "message": "You will work through 1 tickets. This is ticket 1 of 1.\n\nFix it."},
    call(4, "Read", {"file_path": "/app/src/app.py"}, "x" * 1000, 10_000),
    call(10, "Bash", {"command": "bin/democtl status"}, "s" * 100, 11_000),
    call(20, "Bash", {"command": "cat > /tmp/repro.sh <<'EOF'\nbin/democtl emit --n 3\nEOF\nbash /tmp/repro.sh"}, "e" * 50, 12_000),
    call(30, "Edit", {"file_path": "/app/src/app.py", "old_string": "a", "new_string": "b"}, "ok", 13_000),
    call(40, "Bash", {"command": "go test ./..."}, "Exit code 1\n--- FAIL: TestApp", 14_000),
    call(50, "Edit", {"file_path": "/app/src/app.py", "old_string": "b", "new_string": "c"}, "ok", 15_000),
    call(60, "Bash", {"command": "go test ./... && bin/democtl verify"}, "ok", 16_000),
    {"source": "agent", "timestamp": at(70), "message": "Done.", "metrics": {"prompt_tokens": 17_000, "completion_tokens": 50}},
]}

CONFIG = """
driving:
  - '{cmd}{tool}\\s+emit\\b'
checks:
  - '{cmd}go\\s+test\\b'
  - '{cmd}{tool}\\s+verify\\b'
tickets:
  DM-01:
    crux: "the secret moves by re-sealing"
    touchpoints:
      - name: re-seal
        files: ['src/reseal*']
        patterns: ['\\breseal\\(']
"""

PATCH = """diff --git a/src/app.py b/src/app.py
--- a/src/app.py
+++ b/src/app.py
@@ -1 +1 @@
-a
+c
"""


def make_jobs(tmp: Path, timed_out: bool = True) -> tuple[Path, Path]:
    seqs = tmp / "sequences"
    (seqs / "demo" / "testing").mkdir(parents=True)
    (seqs / "demo" / "sequence.toml").write_text('[sequence]\nid = "demo"\ntool = "democtl"\nagent_timeout_sec = 1800\n')
    (seqs / "demo" / "testing" / "trace_metrics.yaml").write_text(CONFIG)
    trial = tmp / "jobs" / "m-demo-p1-fresh-dm-01" / "demo__paired__fresh-DM-01__abc"
    step = trial / "steps" / "s01-dm-01"
    (step / "agent").mkdir(parents=True)
    (step / "verifier").mkdir()
    (step / "agent" / "trajectory.json").write_text(json.dumps(TRAJECTORY))
    (step / "agent" / "claude-code.txt").write_text(
        '{"type":"system","subtype":"api_retry","error_status":429,"retry_delay_ms":5000,"attempt":1}\n'
        '{"type":"system","subtype":"api_retry","error_status":429,"retry_delay_ms":7000,"attempt":2}\n'
        '{"type":"assistant","message":"no throttle here"}\n')
    (step / "verifier" / "reward.json").write_text('{"reward": 1}')
    (step / "verifier" / "segment.patch").write_text(PATCH)
    exc = {"exception_type": "AgentTimeoutError"} if timed_out else None
    (trial / "result.json").write_text(json.dumps({"step_results": [{
        "step_name": "s01-dm-01", "exception_info": exc,
        "agent_execution": {"started_at": "2026-12-05T10:00:00Z", "finished_at": "2026-12-05T10:30:00Z"}}]}))
    return tmp / "jobs", seqs


def test_step_metrics(tmp_path):
    jobs, seqs = make_jobs(tmp_path)
    rows = tm.build_rows(jobs, {}, seqs, None)
    assert len(rows) == 1
    r = rows[0]
    assert (r["sequence"], r["ticket"], r["arm"], r["run"]) == ("demo", "DM-01", "fresh", "p1")
    assert r["solved"] == 1 and r["solved_src"] == "verifier"
    assert r["minutes"] == 30.0
    assert r["calls"] == 8
    assert (r["first_read_s"], r["first_edit_s"], r["first_live_s"]) == (4, 30, 10)
    assert r["chars_read"] == 1000 + 100 + 50 + 2 + len("Exit code 1\n--- FAIL: TestApp") + 2 + 2
    assert r["chars_before_edit"] == 1150
    # `democtl emit` ran inside a script written to /tmp, before the first edit; the write itself is no edit
    assert r["repro_before_edit"] == 1 and r["first_drive_s"] == 20
    assert r["revisions"] == 1
    assert r["compactions"] == 0
    assert r["rate_limit_events"] == 2 and r["throttle_wait_s"] == 12.0
    assert r["throttle_status"] == "THROTTLE-TIMEOUT"
    assert r["crux_touched"] == "0" and r["possible_bypass"] == "1" and r["crux_missing"] == "re-seal"


def test_plain_timeout_and_segments_csv(tmp_path):
    jobs, seqs = make_jobs(tmp_path, timed_out=False)
    seg = tmp_path / "segments.csv"
    with open(seg, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["job", "trial", "step_name", "sequence", "ticket", "reward",
                                           "agent_seconds", "it_delta_net", "n_llm_calls", "compactions", "exception"])
        w.writeheader()
        w.writerow({"job": "m-demo-p1-fresh-dm-01", "trial": "demo__paired__fresh-DM-01__abc", "step_name": "s01-dm-01",
                    "sequence": "demo", "ticket": "DM-01", "reward": "0", "agent_seconds": "1810",
                    "it_delta_net": "4321", "n_llm_calls": "9", "compactions": "2", "exception": "AgentTimeoutError"})
    (jobs / "m-demo-p1-fresh-dm-01" / "demo__paired__fresh-DM-01__abc" / "steps" / "s01-dm-01" / "agent" /
     "claude-code.txt").write_text("")
    r = tm.build_rows(jobs, tm.load_segments([seg]), seqs, None)[0]
    assert (r["solved"], r["new_tokens"], r["calls"], r["compactions"]) == (0, 4321, 9, 2)
    assert r["throttle_status"] == "timeout"
    assert r["possible_bypass"] == ""  # failed steps are not audited


def test_codex_revisions(tmp_path):
    cfg = tm.SeqConfig("demo", make_jobs(tmp_path)[1])
    lines = [
        {"type": "item.completed", "item": {"type": "command_execution", "command": "/bin/bash -lc 'bin/democtl verify'", "exit_code": 1}},
        {"type": "item.completed", "item": {"type": "file_change", "changes": [{"path": "/app/src/app.py", "kind": "update"}]}},
        {"type": "item.completed", "item": {"type": "command_execution", "command": "/bin/bash -lc 'gofmt -w x.go && go test ./...'", "exit_code": 127}},
        {"type": "item.completed", "item": {"type": "command_execution", "command": "/bin/bash -lc 'go test ./...'", "exit_code": 1}},
        {"type": "item.completed", "item": {"type": "command_execution", "command": "/bin/bash -lc 'bin/democtl verify'", "exit_code": 2}},
        {"type": "item.completed", "item": {"type": "file_change", "changes": [{"path": "/tmp/smoke.go", "kind": "add"}]}},
        {"type": "item.completed", "item": {"type": "command_execution", "command": "/bin/bash -lc \"sed -i 's/a/b/' src/app.py\"", "exit_code": 0}},
        {"type": "item.completed", "item": {"type": "command_execution", "command": "/bin/bash -lc 'go test ./...'", "exit_code": 0}},
    ]
    path = tmp_path / "codex.txt"
    path.write_text("\n".join(json.dumps(x) for x in lines) + "\n")
    # the verify failure before any edit and the 127 do not count; two failures then one edit = 1
    assert tm.revisions_codex(path, cfg) == 1


def test_summary_and_cli(tmp_path):
    jobs, seqs = make_jobs(tmp_path)
    out = tmp_path / "out.csv"
    assert tm.main([str(jobs), "--sequences-root", str(seqs), "--csv", str(out)]) == 0
    md = out.with_suffix(".md").read_text()
    assert "| DM-01 | 1/1 |" in md
    assert "Repro before first edit: 1/1 steps." in md
    assert "DM-01 fresh p1: missing re-seal" in md
    assert list(csv.DictReader(open(out)))[0]["throttle_status"] == "THROTTLE-TIMEOUT"


def test_mini_yaml_reads_the_relaybox_config():
    text = (ROOT / "sequences" / "relaybox" / "testing" / "trace_metrics.yaml").read_text()
    cfg = tm.mini_yaml(text)
    assert cfg["tickets"]["RB-07"]["touchpoints"][0]["patterns"][0] == r"\bendpoint_secrets\b"
    assert "emit" in cfg["live_subcommands"]
    try:
        import yaml  # type: ignore
    except ImportError:
        return
    assert cfg == yaml.safe_load(text)
