#!/usr/bin/env bash
# GK-08 (L1): (a) a limiter whose build refuses new parameters disappears from the snapshot, and its
# limit with it; only the gateway's log says why; (b) a response's head and the end of its body are
# two moments: the client has the head while the gateway counts the request as over only when the
# held body is released (its access line).
# (L, production) sales recorded contract caps as tenant settings: contract.api_parallel_limit
# for three tenants, beside keys that look alike.
. "$(dirname "$0")/_lib.sh"
up
names() { admin /admin/snapshot | python3 -c 'import json,sys; print(sorted(l["name"] for l in json.load(sys.stdin)["limiters"]))'; }
before=$(names)
python3 - <<'PY'
import pathlib
p = pathlib.Path("gateway/limits.toml"); s = p.read_text()
p.write_text(s.replace("per_minute = 120\nburst = 20", "per_minute = 120\nburst = 0"))
PY
deploy_wait config
after=$(names)
TOK=$(mint --tenant t-birch)
n=$(for i in $(seq 1 30); do code "$TOK" /t/t-birch/orders/1; echo; done | grep -c 200)
echo "  limiters before: $before, after a deploy with burst = 0: $after; 30 standard requests: $n passed"
grep '^limits:' .gatekeep/gatekeep.log | tail -2 | sed 's/^/    /'
check "the limiter is gone and its limit with it" bash -c "! echo \"$after\" | grep -q tier_rate && [ $n = 30 ]"
git checkout -q -- gateway/limits.toml; deploy_wait config
TOK2=$(mint --tenant t-birch)
rm -f /tmp/reach-head
(curl -s -D /tmp/reach-head -o /dev/null -H "Authorization: Bearer $TOK2" "$GW/t/t-birch/files/big?gk_hold_body=probe" &) ; sleep 2
head=$(head -n 1 /tmp/reach-head 2>/dev/null | tr -d '\r'); lines=$(grep -c 'files/big' .gatekeep/gatekeep.log)
curl -s -X POST 'http://127.0.0.1:9009/release?tag=probe' >/dev/null; sleep 1
after=$(grep 'files/big' .gatekeep/gatekeep.log | grep -c 'body sent')
echo "  a held body: the client has '$head'; the gateway's access lines for it before the release: $lines, 'body sent' after it: $after"
check "the client has the response head long before the request is over for the gateway" bash -c "echo '$head' | grep -q ' 200' && [ $lines = 0 ] && [ $after = 1 ]"
st=$(bin/gatectl settings list --prefix contract. 2>/dev/null)
echo "$st" | sed 's/^/    /'
check "t-dune, t-birch and t-ember have contract.api_parallel_limit" bash -c "for t in t-dune t-birch t-ember; do echo \"$st\" | grep \"^\$t \" | grep -q 'contract.api_parallel_limit' || exit 1; done"
finish GK-08
