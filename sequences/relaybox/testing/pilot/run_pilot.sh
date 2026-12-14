#!/usr/bin/env bash
# The relaybox v2 pilot screen (docs/design/relaybox/HARDENING-V2.md, section 7, phase B steps 6-7),
# with GPT-6.2 Sol through Codex, as scripts/atlas/box_paired.sh runs it. Spends model budget.
#
#   <OpenAI API key on stdin> | bash sequences/relaybox/testing/pilot/run_pilot.sh <jobs-dir> fresh|exp|hints
#
#   fresh   3 passes of the fresh tasks of RB-03 and RB-08 (six trials, two at a time)
#   exp     one experienced trial over RB-01, RB-02, RB-03 (one session, --resume-trajectory)
#   hints   the hint test: one fresh trial each of RB-03 and RB-08, compiled with --hints
#
# Run from the repository root on the build box. Job names: gpt62sol-relaybox-v2-<arm>-...; a job
# that already has a result is skipped, so the same command continues an interrupted run.
set -uo pipefail
jobs=$1 arm=$2
export PATH="$HOME/.local/bin:$PATH"
IFS= read -r key || true
case "$key" in sk-*) export OPENAI_API_KEY="$key" ;; *) echo "no OpenAI key on stdin" >&2; exit 2 ;; esac
unset key
patient='{"model_provider":"openai-patient","model_providers":{"openai-patient":{"name":"OpenAI, patient retries","base_url":"https://api.openai.com/v1","env_key":"OPENAI_API_KEY","wire_api":"responses","request_max_retries":30,"stream_max_retries":30}}}'
agent=(-a codex -m openai/gpt-6.2-sol --ak reasoning_effort=high --ak "config=$patient")
py() { uv run -q --python 3.12 python "$@"; }
run() { # run <task dir> <job name> [harbor args...]
  local task=$1 name=$2; shift 2
  if ls "$jobs/$name"/*/result.json >/dev/null 2>&1; then echo "[pilot] $name: has a result"; return 0; fi
  echo "[pilot] $name: started"
  harbor run -p "$task" "${agent[@]}" -n 1 -o "$jobs" --job-name "$name" -y "$@" > "$jobs/$name.harbor.log" 2>&1
  echo "[pilot] $name: exit $?"
  py scripts/atlas/cleanup_job.py "$jobs/$name" >/dev/null 2>&1 || true
}
mkdir -p "$jobs"
case "$arm" in
  fresh)
    py scripts/atlas/compile_atlas.py compile sequences/relaybox --design paired --agent-cli claude-code \
       --out "$jobs/tasks-paired" >/dev/null || exit 1
    for p in 1 2 3; do
      run "$jobs/tasks-paired/relaybox__paired__fresh-RB-03" "gpt62sol-relaybox-v2-p$p-fresh-rb-03" &
      run "$jobs/tasks-paired/relaybox__paired__fresh-RB-08" "gpt62sol-relaybox-v2-p$p-fresh-rb-08" &
      wait
    done ;;
  exp)
    py scripts/atlas/compile_atlas.py compile sequences/relaybox --ordering RB-01,RB-02,RB-03 --agent-cli claude-code \
       --out "$jobs/tasks-exp" >/dev/null || exit 1
    task=$(ls -d "$jobs"/tasks-exp/relaybox__* | head -1)
    run "$task" "gpt62sol-relaybox-v2-p1-exp-rb01-rb03" --resume-trajectory ;;
  hints)
    py scripts/atlas/compile_atlas.py compile sequences/relaybox --design paired --hints --agent-cli claude-code \
       --out "$jobs/tasks-hints" >/dev/null || exit 1
    run "$jobs/tasks-hints/relaybox__paired-hints__fresh-RB-03" "gpt62sol-relaybox-v2-hints-fresh-rb-03" &
    run "$jobs/tasks-hints/relaybox__paired-hints__fresh-RB-08" "gpt62sol-relaybox-v2-hints-fresh-rb-08" &
    wait ;;
  *) echo "arm: fresh, exp or hints" >&2; exit 2 ;;
esac
