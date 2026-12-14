#!/usr/bin/env bash
# Run both arms of the paired protocol for one chain sequence with a model on Amazon Bedrock.
#
#   <bearer token on stdin> | scripts/atlas/box_paired.sh <model-key> <sequence-dir> <jobs-dir> [run_paired args...]
#
# model-key   harness       Bedrock model
#   opus46    claude-code   us.anthropic.claude-opus-4-6-v1 (every Claude Code model alias set to it)
#   kimi31    kimi-cli      us.moonshotai.kimi-k3.1   (harbor_agents:KimiCliPreinstalled, thinking on;
#                           KIMI_PROFILE=global for global.moonshotai.kimi-k3.1)
#   kimi3     kimi-cli      us.moonshotai.kimi-k3
#   gpt62sol  codex         gpt-6.2-sol on the OpenAI API (stdin carries an OpenAI API key instead)
#   opus55    claude-code   claude-opus-5-5 on the Anthropic API (stdin carries an Anthropic API key)
#
# The token is a short-lived Bedrock-only bearer token for exactly that model
# (scripts/open_models/bedrock_token.py --model <id> --minutes <=720), read from stdin into
# this process's environment only. No long-lived AWS key is on the box. Job names are
# <model-key>-<sequence>-p<pass>-exp / -fresh-<ticket> (run_paired.py); a job with a result is
# not run again, so the same command continues an interrupted sequence.
set -uo pipefail
key=$1 seq=$2 jobs=$3; shift 3
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(cd "$here/../.." && pwd)"
export PATH="$HOME/.local/bin:$PATH"
BEDROCK_URL=https://bedrock-runtime.us-east-1.amazonaws.com
IFS= read -r token || true
case "$key:$token" in gpt*:sk-*|opus5*:sk-ant-*|*:bedrock-api-key-*) ;; *) echo "no bearer token (or API key for gpt*/opus5*) on stdin" >&2; exit 2 ;; esac
unset AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN AWS_PROFILE
args=()
case "$key" in
  opus46)
    model=us.anthropic.claude-opus-4-6-v1
    export AWS_BEARER_TOKEN_BEDROCK="$token" CLAUDE_CODE_USE_BEDROCK=1 AWS_REGION=us-east-1
    # The task container points the AWS SDK at LocalStack (AWS_ENDPOINT_URL); Claude Code's
    # Bedrock client is pinned to the real endpoint. One model for every alias, so the trial
    # makes no call the token does not allow.
    args=(-a claude-code -m "$model")
    for kv in "ANTHROPIC_BEDROCK_BASE_URL=$BEDROCK_URL" "ANTHROPIC_SMALL_FAST_MODEL=$model" \
              "ANTHROPIC_DEFAULT_HAIKU_MODEL=$model" "ANTHROPIC_DEFAULT_SONNET_MODEL=$model" \
              "ANTHROPIC_DEFAULT_OPUS_MODEL=$model" "CLAUDE_CODE_SUBAGENT_MODEL=$model" \
              "AWS_REGION=us-east-1" "ANTHROPIC_SMALL_FAST_MODEL_AWS_REGION=us-east-1"; do
      args+=("--harbor-arg=--ae" "--harbor-arg=$kv")
    done ;;
  kimi31|kimi3)
    # KIMI_PROFILE=global uses the global cross-region profile: the same model, with its own
    # tokens-per-minute quota (Bedrock meters the us. and global. profiles separately).
    profile=${KIMI_PROFILE:-us}
    case "$key" in kimi31) id=$profile.moonshotai.kimi-k3.1 ;; kimi3) id=$profile.moonshotai.kimi-k3 ;; esac
    export PYTHONPATH="$repo/scripts/open_models" OPENAI_API_KEY="$token" ODYSSEY_SECRET_ENV=OPENAI_API_KEY \
           KIMI_MODEL_MAX_CONTEXT_SIZE=262144
    args=(-a harbor_agents:KimiCliPreinstalled -m "openai/$id" "--harbor-arg=--ak" "--harbor-arg=base_url=$BEDROCK_URL/openai/v1") ;;
  gpt62sol)
    # Codex (Harbor's codex agent, baked into the image with Claude Code) on the OpenAI API.
    export OPENAI_API_KEY="$token"
    # A provider that waits out the tokens-per-minute limit: with Codex's default 5 stream retries,
    # late calls of a resumed session (300K+ tokens each) ended whole tickets with ApiRateLimitError
    # when several agents shared the limit (measured 2026-12-01).
    patient='{"model_provider":"openai-patient","model_providers":{"openai-patient":{"name":"OpenAI, patient retries","base_url":"https://api.openai.com/v1","env_key":"OPENAI_API_KEY","wire_api":"responses","request_max_retries":30,"stream_max_retries":30}}}'
    args=(-a codex -m openai/gpt-6.2-sol "--harbor-arg=--ak" "--harbor-arg=config=$patient") ;;
  opus55)
    # Claude Code on the Anthropic API, harness as shipped (aliases and small-model defaults left
    # alone); run_paired.py pins the effort to high, the same as the Sol runs.
    export ANTHROPIC_API_KEY="$token"
    args=(-a claude-code -m anthropic/claude-opus-5-5) ;;
  *) echo "unknown model key $key" >&2; exit 2 ;;
esac
unset token
cd "$repo"
exec uv run -q --python 3.12 python scripts/atlas/run_paired.py "$seq" "${args[@]}" --label "$key" --out "$jobs" \
    --agent-cli claude-code --agent-cli kimi-cli "$@"
