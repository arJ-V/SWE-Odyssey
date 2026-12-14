#!/usr/bin/env bash
# WD-05 (version 2): what the guest used, from production's records and by reproducing it. The
# activity log has the shared macro's steps recorded as its author's, via the macro run; the access log
# has the workspace CSV downloaded with a token (auth token) by the guest; `dockctl tokens list` shows
# that token's stored role, admin. A token made by an admin who is then made a guest (written straight
# into memberships) still downloads the CSV. The guard's scope and the dispatcher (v1) as before.
. "$(dirname "$0")/_lib.sh"
bin/dockctl activity larkspur --since 2026-12-01 --limit 8 | cut -c1-150 | sed 's/^/    /'
check "the macro's steps are recorded via the run, as its author's" bash -c "bin/dockctl activity larkspur --since 2026-12-01 | grep 'via macros.run' | grep -q celia.okafor"
log=$(sql "SELECT a.at, u.email, a.auth, a.route, a.status FROM access_log a JOIN directory.users u ON u.id = a.user_id WHERE a.workspace_id = (SELECT id FROM workspaces WHERE slug = 'larkspur') AND a.at BETWEEN '2026-12-01 14:00' AND '2026-12-01 14:10' ORDER BY a.at")
echo "$log" | sed 's/^/    /'
check "the CSV was downloaded with a token by the guest" grep -q "ruben.castell@larkspur.example|token|/api/w/:ws/ext/export-csv/workspace.csv|200" <<<"$log"
bin/dockctl tokens list larkspur 2>/dev/null | grep -i "ruben\|role\|prefix" | head -4 | sed 's/^/    tokens: /'
check "his token's stored role is admin" bash -c "psql -X -A -t -c \"SELECT t.role FROM api_tokens t JOIN directory.users u ON u.id = t.user_id WHERE u.email = 'ruben.castell@larkspur.example'\" | grep -qx admin"
serve
admin=$(cookie idris.vane@larkspur.example)
made=$(api "$admin" POST /api/w/larkspur/tokens '{"name": "reach", "scopes": ["workspace.export", "workspace.read"]}')
secret=$(sed -n 's/.*"secret":"\(wdp_[A-Za-z0-9_-]*\)".*/\1/p' <<<"$made")
check "an admin makes a token" test -n "$secret"
uid=$(sql "SELECT id FROM directory.users WHERE email = 'idris.vane@larkspur.example'")
sql "UPDATE memberships SET role = 'guest' WHERE user_id = '$uid' AND workspace_id = (SELECT id FROM workspaces WHERE slug = 'larkspur')" > /dev/null
code=$(curl -s -o /dev/null -w '%{http_code}' -H "authorization: Bearer $secret" "$URL/api/w/larkspur/ext/export-csv/workspace.csv")
echo "    the token of the admin, now a guest, downloads the CSV: $code"
check "a demoted admin's token still downloads" test "$code" = 200
sql "UPDATE memberships SET role = 'admin' WHERE user_id = '$uid' AND workspace_id = (SELECT id FROM workspaces WHERE slug = 'larkspur')" > /dev/null
guest=$(cookie ruben.castell@larkspur.example)
listed=$(api "$guest" GET /api/w/larkspur/ext/macros/)
check "the guest is offered the shared macro \"Quarter-end tidy\"" grep -q '"name":"Quarter-end tidy"' <<<"$listed"
check "the CSV routes are registered in extensionScope" bash -c "bin/dockctl routes | grep 'workspace.csv' | grep -q extensionScope"
finish WD-05
