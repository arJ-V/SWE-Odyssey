#!/usr/bin/env bash
# Every gold and known-bad still applies to its start state: base (environment/repo) plus the earlier golds, in chain
# order, on a scratch git copy. Growth streams run this after every change (GROWTH-PLAN.md).
#   bash sequences/duckhouse/testing/golds_apply.sh
set -euo pipefail
SEQ="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
rsync -a --exclude warehouse --exclude .dh --exclude .lake --exclude .sandbox --exclude __pycache__ \
    "$SEQ/environment/repo/" "$work/"
cd "$work"
git init -q && git add -A && git -c user.name=x -c user.email=x@x commit -qm base
status=0
for t in DH-01 DH-02 DH-03 DH-04 DH-05 DH-06 DH-07 DH-08; do
    for kb in "$SEQ/tickets/$t"/known_bad/*.patch; do
        git apply --check "$kb" 2>/dev/null || { echo "FAIL $t known-bad $(basename "$kb")"; status=1; }
    done
    if git apply --check "$SEQ/tickets/$t/gold.patch" 2>/tmp/golds_apply.err; then
        git apply --index "$SEQ/tickets/$t/gold.patch" && git -c user.name=x -c user.email=x@x commit -qm "$t"
        echo "ok   $t"
    else
        echo "FAIL $t: $(head -3 /tmp/golds_apply.err | tr '\n' ' ')"; status=1; break
    fi
done
exit $status
