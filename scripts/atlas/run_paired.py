#!/usr/bin/env python3
"""Run both arms of the paired protocol for one or more chain sequences and print the score.

    python3 scripts/atlas/run_paired.py sequences/ledgerline [sequences/parcelgrid ...] \\
        -a claude-code -m anthropic/<model> --label opus55 --out jobs/paired [--passes 1]
        [--fresh-parallel 2] [--only exp|fresh] [--metric it_delta_net] [--harbor-arg=ARG ...]

For every sequence it compiles `--design paired` (docs/SPEC.md, section 12.4) and runs

  the experienced arm   one trial: the whole chain in one session (`--resume-trajectory`)
  the fresh arm         one trial per ticket: a new agent from the same start state

then removes each trial's Docker leftovers, writes one row per ticket attempt with
`odyssey account` and prints the experience speedup line of scripts/analysis/paired_speedup.py.
Job names are <label>-<sequence>-p<pass>-exp and <label>-<sequence>-p<pass>-fresh-<ticket>, so
a later pass or another sequence adds rows to the same --out and the score is recomputed over
everything with that label. A job that already has a result is not run again.

This spends model budget: one pass of a sequence of N tickets is 2N ticket attempts of up to
30 minutes each. Model API keys come from the environment Harbor runs in. Use `-a oracle`
(no model) to rehearse the mechanics; its rows carry no token counts, so the score prints n/a.
"""

from __future__ import annotations

import argparse
import concurrent.futures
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
from validate_ticket import cleanup_docker, find_trial  # noqa: E402


# Harbor's model-free agents have no session to resume (Harbor refuses --resume-trajectory for them).
NO_SESSION_AGENTS = {"oracle", "nop"}
# Reasoning effort: every harness runs at high effort at least (owner's decision, 2026-12-05);
# everything else about the harness stays as shipped. Codex's own default for gpt-6.2-sol is low,
# so it is set explicitly rather than left to Harbor's adapter default. Claude Code defaults to
# high for Opus 4.6; it is pinned too so a newer default can't lower it. kimi-cli hard-codes
# high once thinking is on (the project's preinstalled adapter turns it on).
HARNESS_EFFORT = {"codex": ["--ak", "reasoning_effort=high"],
                  "claude-code": ["--ak", "reasoning_effort=high"]}


def run_job(harbor: str, task: Path, jobs: Path, job_name: str, agent: str, model: str | None, resume: bool,
            extra: list[str]) -> bool:
    if find_trial(jobs / job_name) is not None:
        print(f"[paired] {job_name}: already has a result, not run again", flush=True)
        return True
    cmd = [harbor, "run", "-p", str(task), "-a", agent, "-n", "1", "-o", str(jobs), "--job-name", job_name, "-y"]
    if model:
        cmd += ["-m", model]
    if resume and agent not in NO_SESSION_AGENTS:
        cmd.append("--resume-trajectory")
    cmd += HARNESS_EFFORT.get(agent, [])
    cmd += extra
    env = dict(os.environ, PATH=f"{Path.home() / '.local' / 'bin'}:{os.environ.get('PATH', '')}")
    jobs.mkdir(parents=True, exist_ok=True)
    with harbor_slots.slot(job_name):
        print(f"[paired] {job_name}: started", flush=True)
        start = time.time()
        with open(jobs / f"{job_name}.harbor.log", "w") as log:
            rc = subprocess.run(cmd, env=env, stdout=log, stderr=subprocess.STDOUT).returncode
        trial = find_trial(jobs / job_name)
        if trial is not None:
            cleanup_docker(trial.name)
    print(f"[paired] {job_name}: {'done' if trial is not None else f'NO RESULT (harbor exit {rc})'} "
          f"in {(time.time() - start) / 60:.1f} min", flush=True)
    return trial is not None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("sequences", nargs="+", type=Path)
    parser.add_argument("-a", "--agent", required=True)
    parser.add_argument("-m", "--model")
    parser.add_argument("--label", required=True, help="names the system under test in job names, e.g. opus55")
    parser.add_argument("--out", type=Path, required=True, help="jobs directory (tasks are compiled into <out>/tasks)")
    parser.add_argument("--passes", type=int, default=1)
    parser.add_argument("--fresh-parallel", type=int, default=2, help="fresh trials started side by side "
                        "(they still queue on the host-wide Harbor slots)")
    parser.add_argument("--only", choices=("exp", "fresh"))
    parser.add_argument("--metric", default="it_delta_net")
    parser.add_argument("--prices", type=Path, default=ROOT / "odyssey" / "prices-2026-11-26.toml",
                        help="price sheet for `odyssey account` (dollar cost)")
    parser.add_argument("--harbor", default=str(Path.home() / ".local" / "bin" / "harbor"))
    parser.add_argument("--agent-cli", action="append", default=[], choices=compile_atlas.AGENT_CLIS,
                        help="bake this harness into the task images (compile_atlas.py --agent-cli); repeatable")
    parser.add_argument("--harbor-arg", action="append", default=[], metavar="ARG",
                        help="an extra argument for every `harbor run` (repeatable), e.g. --harbor-arg=--debug")
    args = parser.parse_args()
    extra = list(args.harbor_arg)
    jobs = args.out.expanduser().resolve()
    label = args.label

    work: list[tuple[Path, str, bool]] = []       # (task, job name, resume)
    for sequence in args.sequences:
        atlas = compile_atlas.load(sequence)
        tasks = compile_atlas.compile_paired(atlas, jobs / "tasks", agent_clis=tuple(args.agent_cli))
        for number in range(1, args.passes + 1):
            prefix = f"{label}-{atlas.seq.id}-p{number}"
            if args.only != "fresh":
                work.append((tasks[0], f"{prefix}-exp", True))
            if args.only != "exp":
                work += [(task, f"{prefix}-{task.name.rsplit('__', 1)[1].lower()}", False) for task in tasks[1:]]

    ok = True
    experienced = [w for w in work if w[2]]
    fresh = [w for w in work if not w[2]]
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.fresh_parallel) + 1) as pool:
        futures = [pool.submit(run_job, args.harbor, task, jobs, name, args.agent, args.model, resume, extra)
                   for task, name, resume in experienced + fresh]
        for future in futures:
            ok = future.result() and ok

    segments = jobs / "segments.csv"
    python = [sys.executable]
    subprocess.run(python + ["-m", "odyssey.cli", "account", str(jobs), "--out", str(segments), "--prices", str(args.prices)],
                   cwd=ROOT, check=False)
    rc = subprocess.run(python + [str(ROOT / "scripts" / "analysis" / "paired_speedup.py"), str(segments),
                                  "--exp-job", f"{label}-*-exp", "--fresh-jobs", f"{label}-*-fresh-*",
                                  "--metric", args.metric, "--json", str(jobs / f"{label}.speedup.json")],
                        cwd=ROOT).returncode
    return 0 if ok and rc == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
