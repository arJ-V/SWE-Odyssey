#!/usr/bin/env python3
"""Validate a whole chain sequence on a Docker host, through Harbor (no model calls).

    python3 scripts/atlas/validate_chain.py sequences/<seq> --work DIR [--offline]
        [--repeat-oracle N] [--only oracle|nop] [--paired] [--keep-docker]

It compiles the full chain as ONE Harbor task (the experienced arm's task) and runs it

  with the oracle agent   every step applies its ticket's reference and deploys it; every step
                          must score 1 (repeat with --repeat-oracle to look for flakes)
  with the nop agent      nothing is done; every step must score 0, with every fail-to-pass test
                          failing cleanly and every pass-to-pass test (the regression checks of
                          earlier tickets included) passing

and prints one line per step. Every step must also have no grader error, no tampering flag, no
Harbor exception and no grader scratch left in main's /tmp, /var/tmp or /dev/shm after its
grading (grade.json "scratch_left": what test.sh found new there once it had scrubbed). With --paired it then compiles `--design paired` and runs the oracle over
each fresh task too (one ticket from its start state, in new containers): each must score 1.

Exit status 0 when everything holds. A report is written to <work>/<job>.report.json; Docker
leftovers of each trial are removed. Runs take a host-wide slot (harbor_slots.py).
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))

import compile_atlas  # noqa: E402
import harbor_slots  # noqa: E402
from validate_ticket import _read, cleanup_docker, find_trial  # noqa: E402


def run_harbor(harbor: str, task: Path, agent: str, jobs: Path, job_name: str, keep_docker: bool) -> tuple[Path | None, float]:
    cmd = [harbor, "run", "-p", str(task), "-a", agent, "-n", "1", "-o", str(jobs), "--job-name", job_name, "-y"]
    env = dict(os.environ, PATH=f"{Path.home() / '.local' / 'bin'}:{os.environ.get('PATH', '')}")
    with harbor_slots.slot(job_name):
        print(f"[chain] {' '.join(cmd)}", flush=True)
        start = time.time()
        log = jobs / f"{job_name}.harbor.log"
        jobs.mkdir(parents=True, exist_ok=True)
        with open(log, "w") as out:
            rc = subprocess.run(cmd, env=env, stdout=out, stderr=subprocess.STDOUT).returncode
        elapsed = time.time() - start
        trial = find_trial(jobs / job_name)
        if trial is not None and not keep_docker:
            cleanup_docker(trial.name)
    if trial is None:
        print(f"[chain] no trial result (harbor exit {rc}); see {log}")
    return trial, elapsed


def evaluate(trial: Path, task: Path, expect_reward: int) -> tuple[list[dict], bool]:
    manifest = json.loads((task / "odyssey.json").read_text())
    result = _read(trial / "result.json") or {}
    by_name = {s.get("step_name"): s for s in result.get("step_results") or []}
    rows, all_ok = [], True
    for step in manifest["steps"]:
        name = step["name"]
        sr = by_name.get(name) or {}
        rewards = ((sr.get("verifier_result") or {}).get("rewards")) or {}
        vdir = trial / "steps" / name / "verifier"
        details = _read(vdir / "details.json") or {}
        grade = _read(vdir / "grade.json") or {}
        timing = _read(vdir / "atlas-step.json") or {}
        grading = _read(task / "steps" / name / "tests" / "grading.json") or {}
        outcomes: dict[str, str] = {}
        for group in ("fail_to_pass", "pass_to_pass", "other"):
            outcomes.update((details.get(group) or {}).get("outcomes") or {})
        problems = []
        if not sr:
            problems.append("step did not run")
        if sr.get("exception_info"):
            problems.append(f"exception {sr['exception_info'].get('exception_type')}")
        if rewards.get("error"):
            problems.append(f"grader error: {grade.get('error')}")
        if rewards.get("tampered"):
            problems.append(f"tampered: {grade.get('tamper_reasons')}")
        # Grader scratch in main's /tmp, /var/tmp or /dev/shm after the step's grading (test.sh
        # lists what is new there once it has scrubbed; lib_scrub.sh): the next step's agent would
        # read it. A grade.json without the field comes from a test.sh that does not check.
        if grade and "scratch_left" not in grade:
            problems.append("grade.json has no scratch_left (test.sh predates the scratch check)")
        elif grade.get("scratch_left"):
            problems.append("grader scratch left in main: " + ", ".join(grade["scratch_left"]))
        if rewards.get("reward") != expect_reward:
            problems.append(f"reward {rewards.get('reward')} != expected {expect_reward}")
        if expect_reward == 0:
            bad_f2p = [t for t in grading.get("fail_to_pass", []) if outcomes.get(t) != "failed"]
            bad_p2p = [t for t in grading.get("pass_to_pass", []) if outcomes.get(t) != "passed"]
            if bad_f2p:
                problems.append("F2P not cleanly failed: " + ", ".join(f"{t}={outcomes.get(t)}" for t in bad_f2p))
            if bad_p2p:
                problems.append("P2P not passing: " + ", ".join(f"{t}={outcomes.get(t)}" for t in bad_p2p))
        else:
            listed = grading.get("fail_to_pass", []) + grading.get("pass_to_pass", [])
            missing = [t for t in listed if t not in outcomes]
            if missing:
                problems.append("listed in [grading] but not reported: " + ", ".join(missing))
        setup = timing.get("setup") or {}
        window = sr.get("verifier") or {}
        rows.append({
            "step": name, "ticket": step["ticket"], "reward": rewards.get("reward"), "expected": expect_reward,
            "ok": not problems, "problems": problems,
            "failed_tests": sorted(t for t, o in outcomes.items() if o != "passed"),
            "setup_sec": setup.get("setup_sec"), "deploy_sec": setup.get("deploy_sec"),
            "verifier_window": [window.get("started_at"), window.get("finished_at")],
        })
        all_ok = all_ok and not problems
    return rows, all_ok


def _seconds(window: list) -> str:
    from datetime import datetime
    try:
        a, b = (datetime.fromisoformat(str(x).replace("Z", "+00:00")) for x in window)
        return f"{(b - a).total_seconds():.0f}"
    except (TypeError, ValueError):
        return "-"


def print_rows(label: str, rows: list[dict]) -> None:
    for r in rows:
        status = "ok" if r["ok"] else "FAIL: " + "; ".join(r["problems"])
        print(f"{label:10} {r['step']:12} {r['ticket']:8} reward {str(r['reward']):>4} (expected {r['expected']})  "
              f"setup {str(r['setup_sec']):>6}s  grade {_seconds(r['verifier_window']):>4}s  {status}", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("sequence", type=Path)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--repeat-oracle", type=int, default=1)
    parser.add_argument("--only", choices=("oracle", "nop"))
    parser.add_argument("--paired", action="store_true", help="also run the oracle over each fresh task")
    parser.add_argument("--harbor", default=str(Path.home() / ".local" / "bin" / "harbor"))
    parser.add_argument("--keep-docker", action="store_true")
    args = parser.parse_args()

    atlas = compile_atlas.load(args.sequence)
    if not atlas.chain:
        raise SystemExit(f"{atlas.seq.id} is not a chain sequence (chain = true in sequence.toml)")
    work = args.work.expanduser().resolve()
    tasks, jobs = work / "tasks", work / "jobs"
    tasks.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%m%d-%H%M%S")
    task = compile_atlas.compile_ordering(atlas, compile_atlas.odesign.explicit(atlas.order), tasks,
                                          offline=args.offline)
    runs: list[tuple[str, Path, str, int]] = []
    if args.only != "nop":
        runs += [(f"oracle{i + 1}" if args.repeat_oracle > 1 else "oracle", task, "oracle", 1)
                 for i in range(max(1, args.repeat_oracle))]
    if args.only != "oracle":
        runs.append(("nop", task, "nop", 0))
    if args.paired:
        paired = compile_atlas.compile_paired(atlas, tasks, offline=args.offline)
        runs += [(p.name.rsplit("__", 1)[1], p, "oracle", 1) for p in paired[1:]]

    report = {"sequence": atlas.seq.id, "task": str(task), "runs": []}
    all_ok = True
    for label, path, agent, expect in runs:
        job_name = f"chain-{atlas.seq.id}-{label.lower()}-{stamp}"
        trial, elapsed = run_harbor(args.harbor, path, agent, jobs, job_name, args.keep_docker)
        if trial is None:
            all_ok = False
            report["runs"].append({"label": label, "agent": agent, "ok": False, "problems": ["no trial result"]})
            print(f"{label:10} FAIL: no trial result")
            continue
        rows, ok = evaluate(trial, path, expect)
        print_rows(label, rows)
        all_ok = all_ok and ok
        report["runs"].append({"label": label, "agent": agent, "task": str(path), "trial": str(trial), "ok": ok,
                               "elapsed_sec": round(elapsed, 1), "steps": rows})
    report["ok"] = all_ok
    out = work / f"chain-{atlas.seq.id}-{stamp}.report.json"
    out.write_text(json.dumps(report, indent=1))
    print(f"[chain] {'PASS' if all_ok else 'FAIL'}; report {out}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
