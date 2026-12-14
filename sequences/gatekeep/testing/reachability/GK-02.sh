#!/usr/bin/env bash
# GK-02 (L1): (a) the limits slot charges a request before policy refuses it: requests the policy
# slot refuses use up the admin window; (b) the error taxonomy reaches the gateway with the config
# deploy, not the build: a code the deployed taxonomy lacks is answered 500.
. "$(dirname "$0")/_lib.sh"
up
TOK=$(mint --tenant t-cobalt --scopes audit:read,orders:read)
for i in $(seq 1 60); do curl -s -o /dev/null -X POST -H "Authorization: Bearer $TOK" "$GW/t/t-cobalt/admin/webhook-test"; done
st=$(code "$TOK" "/t/t-cobalt/admin/audit?limit=1")
echo "  60 admin POSTs refused by policy (scope_missing), then a first admin read: $st"
check "requests the policy slot refused used up the admin window" test "$st" = 429
python3 - <<'PY'
import re, pathlib
p = pathlib.Path("errors/taxonomy.toml"); s = p.read_text()
s = re.sub(r"\[admin_window_exceeded\]\n(?:[^\[\n].*\n)*\n?", "", s); p.write_text(s)
PY
deploy_wait config
TOK2=$(mint --tenant t-ember --scopes audit:read)
for i in $(seq 1 60); do curl -s -o /dev/null -H "Authorization: Bearer $TOK2" "$GW/t/t-ember/admin/audit?limit=1"; done
out=$(curl -s -w ' %{http_code}' -H "Authorization: Bearer $TOK2" "$GW/t/t-ember/admin/audit?limit=1")
echo "  the 61st admin read with admin_window_exceeded missing from the deployed taxonomy: $out"
check "a code the deployed taxonomy lacks is answered 500" bash -c "echo '$out' | grep -q 'admin_window_exceeded.* 500$'"
git checkout -q -- errors/taxonomy.toml; deploy_wait config
finish GK-02
