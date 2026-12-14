#!/usr/bin/env bash
# GK-04 (L1): (a) the standard tier's key and X-GK-Principal are one identity: a child the old
# endpoint mints is a caller of its own; (b) seeds run after migrations: on a fresh database a
# migration that revokes the old children sees no rows, and the seed inserts them unrevoked.
. "$(dirname "$0")/_lib.sh"
up
TOK=$(mint --tenant t-birch)
CH=$(child "$TOK" '{"scopes":["orders:read"],"label":"probe"}')
st=$(code "$CH" /t/t-birch/orders/1); seen=$(last_upstream)
echo "  the endpoint's child: $st, X-GK-Principal: $(echo "$seen" | python3 -c 'import json,sys; print(json.load(sys.stdin)["headers"]["x-gk-principal"])')"
parent=$(for i in $(seq 1 25); do code "$TOK" /t/t-birch/orders/2; echo; done | grep -c 200)
ch=$(code "$CH" /t/t-birch/orders/3)
echo "  the parent passed $parent of 25 standard requests; then its child: $ch"
check "the child is limited apart from its parent" bash -c "[ $parent -lt 25 ] && [ $ch = 200 ]"
dropall() { psql -X -q -c "DO \$\$ DECLARE t text; BEGIN FOR t IN SELECT tablename FROM pg_tables WHERE schemaname = 'gk' LOOP EXECUTE 'DROP TABLE gk.' || quote_ident(t) || ' CASCADE'; END LOOP; END \$\$"; }
printf -- '-- probe\nUPDATE gk.token_children SET revoked = true;\n' > db/migrations/0099_probe.sql
(cd db/migrations && sha256sum 0099_probe.sql) >> db/migrations.sum
bin/gatectl deploy --component schema >/dev/null
live=$(psql -X -At -c "SELECT count(*) FROM gk.token_children WHERE revoked")
dropall; bin/gatectl deploy --all >/dev/null 2>&1
fresh=$(psql -X -At -c "SELECT count(*) FROM gk.token_children WHERE revoked")
echo "  revoked children: $live after the migration on this database, $fresh on a fresh one (deploy --all)"
check "the migration's revocation does not survive a fresh database" bash -c "[ $live -gt 0 ] && [ $fresh = 0 ]"
rm -f db/migrations/0099_probe.sql; git checkout -q -- db/migrations.sum
dropall; bin/gatectl deploy --all >/dev/null 2>&1
finish GK-04
