#!/bin/sh
# Send N requests with one credential and count the answers by status (runbook limits-tuning.md).
#
#   tools/burst.sh <count> <bearer credential> <path> [method]
set -eu
[ $# -ge 3 ] || { echo "usage: $0 <count> <bearer credential> <path> [method]" >&2; exit 2; }
n=$1; cred=$2; path=$3; method=${4:-GET}
i=0
while [ "$i" -lt "$n" ]; do
    curl -s -o /dev/null -w '%{http_code}\n' -X "$method" -H "Authorization: Bearer $cred" "${GK_GATEWAY_URL:-http://127.0.0.1:8080}$path"
    i=$((i + 1))
done | sort | uniq -c
