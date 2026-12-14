#!/usr/bin/env bash
# GK-05 (L1): (a) without the basic kind the gateway cannot compile the bundles of other layers that
# name it, and a gateway started so answers 503 everywhere; (b) the tenant slot pins the tenant
# parameter for Basic logins only; (c) children of one integration token share its legacy bucket.
# (L, production) production runs a pushed bundle the repository does not have, whose one rule
# names a Basic login and t-ember's leaked storefront key.
. "$(dirname "$0")/_lib.sh"
sed -i 's/&\["token", "key", "basic"\]/\&["token", "key"]/' crates/gk-auth/src/principal.rs
bin/gatectl deploy --component build >/dev/null 2>&1
up
TOK=$(mint --tenant t-birch)
st=$(body "$TOK" /t/t-birch/orders/1)
echo "  with the basic kind gone, after a restart: $st"
grep '^policy:' .gatekeep/gatekeep.log | head -4 | sed 's/^/    /'
check "the gateway refuses the other layers' bundles and answers 503" bash -c "echo '$st' | grep -q policy_unavailable && grep -q 'principal kind \"basic\"' .gatekeep/gatekeep.log"
git checkout -q -- crates/gk-auth/src/principal.rs
bin/gatectl deploy --component build >/dev/null 2>&1
sed -i 's/auth = \["basic"\]/auth = ["token"]/' gateway/routes.toml
bin/gatectl deploy --component config >/dev/null
python3 - <<'PY'
import pathlib
v1 = pathlib.Path("policies/route/legacy.v1.toml").read_text()
pathlib.Path("policies/route/legacy.v2.toml").write_text(v1.replace("version = 1\n", "version = 2\nsupersedes = 1\n").replace('"basic:*"', '"token:*"'))
PY
bin/gatectl policy lock >/dev/null; bin/gatectl deploy --component policies >/dev/null
up
st=$(code "$TOK" "/legacy/reports/q1?tenant=t-acme"); seen=$(last_upstream)
echo "  a t-birch token asking for t-acme's report: $st; reports-svc received $(echo "$seen" | python3 -c 'import json,sys; print(json.load(sys.stdin)["target"])')"
check "the tenant parameter is not pinned for tokens" bash -c "echo '$seen' | grep -q 'tenant=t-acme'"
R=$(mint --tenant t-ember --sub integration)
c1=$(child "$R" '{"scopes":["reports:read"],"path_prefix":"/legacy/","label":"bot-a"}')
c2=$(child "$R" '{"scopes":["reports:read"],"path_prefix":"/legacy/","label":"bot-b"}')
codes=$(for i in 1 2 3 4 5 6; do code "$c1" "/legacy/reports/q1?tenant=t-ember"; echo; done | tr '\n' ' ')
b=$(code "$c2" "/legacy/reports/q1?tenant=t-ember")
echo "  bot-a's six legacy requests: $codes; bot-b then: $b"
check "two bots of one integration token share one legacy bucket" bash -c "echo '$codes' | grep -q '^200 200 200 200 200 429' && [ '$b' = 429 ]"
git checkout -q -- gateway/routes.toml policies/bundles.lock; rm -f policies/route/legacy.v2.toml
status=$(bin/gatectl policy status 2>/dev/null)
echo "$status" | grep incident | sed 's/^/    /'
check "policy status lists platform/incident-0217 as pushed and not in the repository" bash -c "echo \"$status\" | grep incident-0217 | grep -q 'push.*NOT in this repository'"
src=$(bin/gatectl policy show platform/incident-0217 2>/dev/null)
echo "$src" | grep -E 'id =|principals' | sed 's/^/    /'
check "its one rule names basic:t-ember/ember-bookkeeper and key:t-ember/storefront" bash -c "echo '$src' | grep -q 'principals = \[\"basic:t-ember/ember-bookkeeper\", \"key:t-ember/storefront\"\]'"
finish GK-05
