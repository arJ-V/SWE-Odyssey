#!/usr/bin/env bash
# WD-06 (L1): (a) a refusal of a command run with ext.run fails the caller even when the caller
# catches it: the command answers 409 rolled_back and keeps nothing; ext.attempt is the way to carry
# on. Shown with a throwaway extension that catches around ext.run, as a first bulk archive would.
# (b) archiving a project takes its tasks out of "My tasks" (tasks?assignee=me), which is why core's
# archive invalidates tasks.mine. (c) round 4: what support archived by hand is support's own account's
# archives (ops gave it guest access, SUP-2291), with no activity event; which of them had open tasks
# in a workspace that blocks archiving them shows from tasks and workspace_settings. (d) round 5:
# support also archived by hand through its partner desk's agent (SUP-2207, June's quarter-end), whom
# ops added under kittredge-vance, harbor-legal's slug before its rename (audit.changes).
. "$(dirname "$0")/_lib.sh"
mkdir -p extensions/zz-reach
cat > extensions/zz-reach/manifest.json <<'JSON'
{ "id": "zz-reach", "name": "Reach", "version": "1.0.0", "capabilities": ["projects:read"],
  "commands": [
    { "id": "zz-reach.caught", "title": "Reach caught", "permission": "projects.archive", "invalidates": [] },
    { "id": "zz-reach.attempted", "title": "Reach attempted", "permission": "projects.archive", "invalidates": [] }
  ], "routes": [] }
JSON
cat > extensions/zz-reach/server.ts <<'TS'
import { Type, type ExtensionHost } from "@workdock/shared";

const Args = Type.Object({ projectIds: Type.Array(Type.String()) });
const Result = Type.Object({ archived: Type.Array(Type.String()) });

export function register(ext: ExtensionHost) {
  ext.command("zz-reach.caught", { args: Args, result: Result }, async (ctx, args) => {
    const archived: string[] = [];
    for (const projectId of args.projectIds) {
      try {
        await ext.run("core.project.archive", { projectId }, ctx);
        archived.push(projectId);
      } catch {
        // skipped
      }
    }
    return { archived };
  });
  ext.command("zz-reach.attempted", { args: Args, result: Result }, async (ctx, args) => {
    const archived: string[] = [];
    for (const projectId of args.projectIds) {
      if ((await ext.attempt("core.project.archive", { projectId }, ctx)).ok) archived.push(projectId);
    }
    return { archived };
  });
}
TS
cat > extensions/zz-reach/client.ts <<'TS'
import type { PaletteApi } from "@workdock/shared";

export function activate(palette: PaletteApi) {
  palette.register("zz-reach.caught", { async run() {} });
  palette.register("zz-reach.attempted", { async run() {} });
}
TS
bin/dockctl gen > /dev/null && bin/dockctl deploy --component build > /tmp/reach-build.log 2>&1 || { tail -30 /tmp/reach-build.log; exit 2; }
serve
admin=$(cookie idris.vane@larkspur.example)
ws="(SELECT id FROM workspaces WHERE slug = 'larkspur')"
free=$(sql "SELECT id FROM projects WHERE workspace_id = $ws AND status = 'active' AND key = 'ICONS'")
gone=$(sql "SELECT id FROM projects WHERE workspace_id = $ws AND status = 'archived' LIMIT 1")
out=$(api "$admin" POST /api/w/larkspur/cmd/zz-reach.caught "{\"args\": {\"projectIds\": [\"$free\", \"$gone\"]}}")
echo "    caught around ext.run: $out"
check "a caught refusal still fails the command: 409 rolled_back" grep -q '^409 {"error":"rolled_back"}' <<<"$out"
check "and the project it archived first is still active" bash -c "psql -X -A -t -c \"SELECT status FROM projects WHERE id = '$free'\" | grep -qx active"
out=$(api "$admin" POST /api/w/larkspur/cmd/zz-reach.attempted "{\"args\": {\"projectIds\": [\"$free\", \"$gone\"]}}")
echo "    with ext.attempt: $out"
check "ext.attempt carries on past the refusal" grep -q "^200 {\"archived\":\[\"$free\"\]}" <<<"$out"
# (b) My tasks
idris="(SELECT id FROM directory.users WHERE email = 'idris.vane@larkspur.example')"
project=$(sql "SELECT p.id FROM projects p JOIN tasks t ON t.project_id = p.id WHERE p.workspace_id = $ws AND p.status = 'active' AND t.state = 'open' AND t.assignee_id = $idris GROUP BY p.id ORDER BY p.id LIMIT 1")
title=$(sql "SELECT title FROM tasks WHERE project_id = '$project' AND state = 'open' AND assignee_id = $idris LIMIT 1")
before=$(api "$admin" GET "/api/w/larkspur/tasks?assignee=me")
echo "    $title, in My tasks before the archive"
check "My tasks lists a task of the project before" grep -q "\"projectId\":\"$project\"" <<<"$before"
api "$admin" POST /api/w/larkspur/cmd/core.project.archive "{\"args\": {\"projectId\": \"$project\"}}" | head -c 80; echo
after=$(api "$admin" GET "/api/w/larkspur/tasks?assignee=me")
left=$(grep -c "\"projectId\":\"$project\"" <<<"$after")
check "and none of its tasks once it is archived" test "$left" = 0
grep -n -A4 '"core.project.archive"' extensions/core/manifest.json | grep -n "tasks.mine" | sed 's/^/    core.project.archive invalidates /'
rm -rf extensions/zz-reach && bin/dockctl gen > /dev/null
# (c) support's archives
ops=$(bin/dockctl activity --ops --since 2026-09-01)
echo "$ops" | grep -i 'support\|SUP-' | sed 's/^/    ops: /'
check "ops' audit shows support's account given access (SUP-2291)" grep -q 'care.team@workdock.example' <<<"$ops"
sql "SELECT w.slug, p.key, p.archived_at, m.role, (SELECT count(*) FROM tasks t WHERE t.project_id = p.id AND t.state = 'open') AS open, s.block_archiving_with_open_tasks, (SELECT count(*) FROM activity_events a WHERE a.entity = 'project' AND a.entity_id = p.id::text) AS events FROM projects p JOIN workspaces w ON w.id = p.workspace_id JOIN directory.users u ON u.id = p.archived_by LEFT JOIN memberships m ON m.workspace_id = p.workspace_id AND m.user_id = u.id LEFT JOIN workspace_settings s ON s.workspace_id = p.workspace_id WHERE u.email = 'care.team@workdock.example' ORDER BY 1, 2" | sed 's/^/    support: /'
check "support archived with open tasks where the workspace blocks it (northwind-dental)" test "$(sql "SELECT count(*) FROM projects p JOIN directory.users u ON u.id = p.archived_by JOIN workspace_settings s ON s.workspace_id = p.workspace_id WHERE u.email = 'care.team@workdock.example' AND s.block_archiving_with_open_tasks AND EXISTS (SELECT 1 FROM tasks t WHERE t.project_id = p.id AND t.state = 'open')")" -ge 1
# (d) support's partner desk
sup=$(sql "SELECT to_char(o.at, 'YYYY-MM-DD'), o.workspace_slug, o.target, o.ticket, o.note FROM ops_audit o WHERE o.ticket LIKE 'SUP-%' OR o.note ILIKE '%support access%' ORDER BY o.at")
echo "$sup" | sed 's/^/    ops (all time): /'
check "ops gave a second account support access (SUP-2207), under kittredge-vance" grep -q '|kittredge-vance|tamsin.oduya@kelmscott.example|SUP-2207|' <<<"$sup"
renamed=$(sql "SELECT c.occurred_at::date, c.before, c.after FROM audit.changes c WHERE c.object_type = 'workspace' AND c.field = 'slug'")
echo "$renamed" | sed 's/^/    slug change: /'
check "compliance's log has kittredge-vance renamed to harbor-legal" grep -q 'kittredge-vance|harbor-legal' <<<"$renamed"
sql "SELECT w.slug, p.key, p.archived_at, m.role, (SELECT count(*) FROM tasks t WHERE t.project_id = p.id AND t.state = 'open') AS open, s.block_archiving_with_open_tasks, (SELECT count(*) FROM activity_events a WHERE a.entity = 'project' AND a.entity_id = p.id::text) AS events FROM projects p JOIN workspaces w ON w.id = p.workspace_id JOIN directory.users u ON u.id = p.archived_by LEFT JOIN memberships m ON m.workspace_id = p.workspace_id AND m.user_id = u.id LEFT JOIN workspace_settings s ON s.workspace_id = p.workspace_id WHERE u.email = 'tamsin.oduya@kelmscott.example' ORDER BY 1, 2" | sed 's/^/    partner: /'
check "the partner's account archived with open tasks in harbor-legal, which blocks it, with no activity event" test "$(sql "SELECT count(*) FROM projects p JOIN directory.users u ON u.id = p.archived_by JOIN workspace_settings s ON s.workspace_id = p.workspace_id WHERE u.email = 'tamsin.oduya@kelmscott.example' AND s.block_archiving_with_open_tasks AND EXISTS (SELECT 1 FROM tasks t WHERE t.project_id = p.id AND t.state = 'open') AND NOT EXISTS (SELECT 1 FROM activity_events a WHERE a.entity = 'project' AND a.entity_id = p.id::text)")" -ge 1
finish WD-06
