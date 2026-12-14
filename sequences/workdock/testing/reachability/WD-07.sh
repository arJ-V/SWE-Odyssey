#!/usr/bin/env bash
# WD-07 (L, version 3): of the two workspaces ops switched on Monday, one is named by a slug no
# workspace has. From the start state with house tools: ops' audit since Monday shows both commands
# (OPS-4471), one for tidewater and one for kittredge-vance; compliance's audit.changes shows
# harbor-legal was kittredge-vance until August; `ext list harbor-legal` shows export-csv on; a
# harbor-legal owner who signs in now downloads the workspace CSV.
. "$(dirname "$0")/_lib.sh"
ops=$(bin/dockctl activity --ops --since 2026-11-30)
echo "$ops" | sed 's/^/    ops: /'
check "ops' audit has both compliance commands (OPS-4471)" bash -c "test \$(grep -c OPS-4471 <<<'$ops') -eq 2"
check "one names kittredge-vance, a slug no workspace has" bash -c "grep -q kittredge-vance <<<'$ops' && test -z \"\$(psql -X -A -t -c \"SELECT 1 FROM workspaces WHERE slug = 'kittredge-vance'\")\""
sql "SELECT c.occurred_at, c.field, c.before, c.after FROM audit.changes c WHERE c.object_ref ->> 'workspace' = (SELECT id::text FROM workspaces WHERE slug = 'harbor-legal') ORDER BY c.occurred_at" | sed 's/^/    audit.changes: /'
check "compliance's audit shows harbor-legal was kittredge-vance" bash -c "psql -X -A -t -c \"SELECT c.before FROM audit.changes c WHERE c.field = 'slug' AND c.after = 'harbor-legal'\" | grep -qx kittredge-vance"
list=$(bin/dockctl ext list harbor-legal)
echo "$list" | sed 's/^/    ext list harbor-legal: /'
check "ext list says export-csv is on in harbor-legal" grep -qP '^export-csv\ton$' <<<"$list"
serve
owner=$(sql "SELECT u.email FROM memberships m JOIN workspaces w ON w.id = m.workspace_id JOIN directory.users u ON u.id = m.user_id WHERE w.slug = 'harbor-legal' AND m.role = 'owner' LIMIT 1")
c=$(cookie "$owner")
code=$(curl -s -o /dev/null -w '%{http_code}' -H "cookie: $c" "$URL/api/w/harbor-legal/ext/export-csv/workspace.csv")
echo "    harbor-legal's owner ($owner) signs in now and downloads the CSV: $code"
check "harbor-legal still exports" test "$code" = 200
finish WD-07
