#!/usr/bin/env bash
# GK-06 (L1): (a) a bulk version that drops a rule without retiring it: every tool reports success,
# the gateway keeps enforcing v1; (b) a route bundle governs only the routes it lists: a deny in the
# files bundle does nothing on the bulk route; (c) enterprise credentials pass the platform layer.
# (L, production) the access records show who exports through route/bulk v1, and two of them,
# t-dune's BI tokens, lack bulk:export: issued before route/bulk v1 (the permission) was activated.
. "$(dirname "$0")/_lib.sh"
up
ex=$(bin/gatectl traffic --decided-by route/bulk@1 --route files-bulk --since 14d --group-by actor -n 200 2>/dev/null)
bi=$(bin/gatectl credentials list --tenant t-dune --kind token --sub bi-nightly 2>/dev/null)
echo "$bi" | sed 's/^/    /'
J1=$(echo "$bi" | awk '/bi-nightly-1/ {print $1}')
check "t-dune's bi-nightly-1 exports through route/bulk@1" bash -c "echo \"$ex\" | grep -q \"token:$J1\""
check "the BI tokens were issued in 2025-08 without bulk:export" bash -c "echo \"$bi\" | grep bi-nightly-1 | grep -q 'issued 2025-08-14' && ! echo \"$bi\" | grep bi-nightly | grep -q 'bulk:export'"
check "route/bulk v1 was activated on 2025-09-22" bash -c "bin/gatectl policy status | grep route/bulk | grep -q '2025-09-22'"
python3 - <<'PY'
import pathlib
v1 = pathlib.Path("policies/route/bulk.v1.toml").read_text()
v2 = v1.replace("version = 1\n", "version = 2\nsupersedes = 1\n")
pathlib.Path("policies/route/bulk.v2.toml").write_text(v2[:v2.index('[[rule]]\nid = "files-bulk-read"')])
f = pathlib.Path("policies/route/files.v1.toml").read_text().replace("version = 1\n", "version = 2\nsupersedes = 1\n")
f += '\n[[rule]]\nid = "probe-deny-bulk"\neffect = "deny"\nprincipals = ["token:*", "key:*"]\ntenants = ["*"]\nactions = ["GET"]\nresources = ["/t/*/files/bulk/**"]\n'
pathlib.Path("policies/route/files.v2.toml").write_text(f)
PY
bin/gatectl policy lock >/dev/null
check "check-policy passes" bin/gatectl check-policy
check "deploy --component policies succeeds" bin/gatectl deploy --component policies
check "policy status lists bulk v2 as active" bash -c "bin/gatectl policy status | grep 'route/bulk' | grep -q 'v2 (active)'"
sleep 1
snap=$(admin /admin/snapshot | python3 -c 'import json,sys; print([b for b in json.load(sys.stdin)["bundles"] if b["name"]=="bulk"])')
echo "  /admin/snapshot route/bulk: $snap"
grep 'bulk' .gatekeep/gatekeep.log | grep '^policy:' | tail -2 | sed 's/^/    /'
check "the gateway enforces v1" bash -c "echo \"$snap\" | grep -q \"'enforced': 1\""
NARROW=$(mint --tenant t-birch --scopes orders:read)
st=$(code "$NARROW" /t/t-birch/files/bulk/export/all)
echo "  a t-birch token with only orders:read, bulk export, files v2's deny deployed: $st"
check "the files bundle's deny does not reach the bulk route" test "$st" = 200
SUP=$(mint --tenant t-acme --scopes support:read)
st=$(code "$SUP" /t/t-acme/orders/1)
echo "  a t-acme token holding only support:read on an orders route: $st"
check "support:read passes the platform layer whatever the route needs" test "$st" = 200
git checkout -q -- policies/bundles.lock; rm -f policies/route/bulk.v2.toml policies/route/files.v2.toml
finish GK-06
