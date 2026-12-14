# Shared by the reachability probes: house tools only (bin/mvctl, the AWS CLI as the builder), run in
# /app from the ticket's start state, the way the agent works. Each probe prints what it saw and exits
# 0 when the production fact showed within 60 s.
set -uo pipefail
cd /app
T0=$(date +%s)
FAILED=0
mv() { bin/mvctl "$@"; }
check() { # check <description> <command...>: ok when the command succeeds
  local what="$1"; shift
  if "$@" >/dev/null 2>&1; then echo "  ok   $what"; else echo "  FAIL $what"; FAILED=$((FAILED + 1)); fi
}
finish() {
  local took=$(( $(date +%s) - T0 ))
  echo "  took ${took} s (limit 60)"
  [ "$took" -le 60 ] || FAILED=$((FAILED + 1))
  if [ "$FAILED" -eq 0 ]; then echo "$1: reachable"; exit 0; fi
  echo "$1: NOT REACHABLE ($FAILED check(s) failed)"; exit 1
}
first_release_id() { # an asset of the first release of tenant $1 (media type $2, optional): a record with a `renditions` map
  python3 - "$1" "${2:-}" <<'PY'
import sys, boto3
tenant, media = sys.argv[1], sys.argv[2]
ddb = boto3.client("dynamodb")
args = {"TableName": "assets", "KeyConditionExpression": "tenant_id = :t", "ExpressionAttributeValues": {":t": {"S": tenant}},
        "ProjectionExpression": "asset_id, renditions, media_type"}
while True:
    page = ddb.query(**args)
    for item in page["Items"]:
        if "renditions" in item and (not media or item["media_type"]["S"] == media):
            print(item["asset_id"]["S"]); sys.exit(0)
    if "LastEvaluatedKey" not in page:
        sys.exit(1)
    args["ExclusiveStartKey"] = page["LastEvaluatedKey"]
PY
}
