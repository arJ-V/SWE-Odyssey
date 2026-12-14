#!/usr/bin/env bash
# tfwrap: the pre-planectl wrapper, kept for the old CI image (ci-legacy) until it is retired.
#
#   tools/legacy/tfwrap.sh <service> <env> plan|apply [extra terraform args]
#
# State lived at s3://tp-tfstate/<service>/<env>.tfstate. No policy check, no protected
# environments, no journal: use bin/planectl for anything new.
set -euo pipefail

service="${1:?service}"
env="${2:?env}"
action="${3:?plan|apply}"
shift 3

TF="${TF_BIN:-terraform}"
dir="$(cd "$(dirname "$0")/../.." && pwd)/stacks/${env}/${service}"
[ -d "$dir" ] || { echo "tfwrap: no stack directory $dir" >&2; exit 1; }

cd "$dir"
"$TF" init -input=false -reconfigure \
  -backend-config="bucket=tp-tfstate" \
  -backend-config="key=${service}/${env}.tfstate" \
  -backend-config="region=us-east-1"

case "$action" in
  plan)  "$TF" plan -input=false -var "env=${env}" -var "service=${service}" "$@" ;;
  apply) "$TF" apply -input=false -auto-approve -var "env=${env}" -var "service=${service}" "$@" ;;
  *)     echo "tfwrap: unknown action $action" >&2; exit 2 ;;
esac
