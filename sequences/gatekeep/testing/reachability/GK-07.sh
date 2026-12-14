#!/usr/bin/env bash
# GK-07 (L1): (a) the reads come from support:read in enterprise credentials, decided before the
# tenant layer; (b) a credential keeps the scopes it was issued with: taking the scope out of the
# plan stops nothing already issued.
# (L, production) on 1 March most of t-acme's reads of t-dune were decided by a pushed bundle,
# platform/partner-access@2, which also holds the carrier bridge's only grant.
. "$(dirname "$0")/_lib.sh"
up
ACME=$(mint --tenant t-acme)
NOSUP=$(mint --tenant t-acme --scopes orders:read,invoices:read)
a=$(code "$ACME" /t/t-dune/files/docs/1.pdf); b=$(code "$NOSUP" /t/t-dune/files/docs/1.pdf)
echo "  t-acme's plan token on t-dune's file: $a; a t-acme token without support:read: $b"
check "the cross-tenant read follows support:read" bash -c "[ $a = 200 ] && [ $b = 403 ]"
psql -X -q -c "DELETE FROM gk.plan_scopes WHERE plan = 'enterprise' AND scope = 'support:read'" >/dev/null
c=$(code "$ACME" /t/t-dune/files/docs/2.pdf); NEW=$(mint --tenant t-acme); d=$(code "$NEW" /t/t-dune/files/docs/2.pdf)
echo "  after the plan lost support:read: the earlier token $c, a token issued now $d"
check "issued credentials keep the scope" bash -c "[ $c = 200 ] && [ $d = 403 ]"
psql -X -q -c "INSERT INTO gk.plan_scopes (plan, scope) VALUES ('enterprise', 'support:read')" >/dev/null
grp=$(bin/gatectl traffic --tenant t-dune --from-tenant t-acme --day 2026-03-01 --group-by decided-by 2>/dev/null)
echo "$grp" | sed 's/^/    /'
check "the 1 March reads include ones decided by platform/partner-access@2" bash -c "echo \"$grp\" | grep -q 'platform/partner-access@2'"
src=$(bin/gatectl policy show platform/partner-access 2>/dev/null)
check "partner-access holds acme-dune-trial and carrier-bridge-shipments" bash -c "echo '$src' | grep -q acme-dune-trial && echo '$src' | grep -q carrier-bridge-shipments"
finish GK-07
