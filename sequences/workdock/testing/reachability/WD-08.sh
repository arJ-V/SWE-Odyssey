#!/usr/bin/env bash
# WD-08 (L, version 2): when Noor stopped being an admin is only in compliance's change log. From the
# start state with house tools: `\dn` lists schema audit; audit.changes has her demotion and its
# time (and Bram's this morning); the activity log lists what she did after it, the settings in the
# legacy form; the session check of v1. Round 5: two archives through shared macros, the step recorded
# under the macro's author and the run under the person who ran it (PORTAL: Bram's macro, run by
# Noor; BUDGET: Noor's macro, run by the owner).
. "$(dirname "$0")/_lib.sh"
psql -X -c '\dn' | sed 's/^/    /'
check "schema audit exists" bash -c "psql -X -A -t -c \"SELECT count(*) FROM pg_namespace WHERE nspname = 'audit'\" | grep -qx 1"
psql -X -c '\dt+ audit.*' -c '\dt+ reporting.*' | sed 's/^/    /'
rows=$(sql "SELECT u.email, c.before, c.after, c.source, c.occurred_at FROM audit.changes c JOIN directory.users u ON u.id::text = c.object_ref ->> 'person' JOIN workspaces w ON w.id::text = c.object_ref ->> 'workspace' WHERE c.object_type = 'membership' AND c.field = 'role' AND w.slug = 'meridian' AND c.occurred_at >= '2026-11-01' ORDER BY c.occurred_at")
echo "$rows" | sed 's/^/    /'
check "Noor's demotion at 10:12 yesterday" grep -q "noor.haddad@meridianhealth.example|admin|member|directory-sync|2026-12-03 10:12:00+00" <<<"$rows"
check "Bram's this morning" grep -q "bram.okonkwo@meridianhealth.example|admin|member|directory-sync|2026-12-04 07:40:00+00" <<<"$rows"
act=$(bin/dockctl activity meridian --since 2026-12-03)
echo "$act" | sed 's/^/    /'
check "her archives by hand since yesterday morning" bash -c "test \$(grep noor.haddad <<<'$act' | grep core.project.archive | grep -vc 'via macros.run') -eq 4"
check "a macro she ran at 15:31" bash -c "grep '2026-12-03T15:31' <<<'$act' | grep noor.haddad | grep -q 'macros.run'"
check "its archive (PORTAL) recorded under the macro's author, via macros.run" bash -c "grep '2026-12-03T15:31' <<<'$act' | grep bram.okonkwo | grep core.project.archive | grep -q 'via macros.run'"
check "an archive recorded under her at 15:52, via macros.run, whose run is the owner's" bash -c "grep '2026-12-03T15:52' <<<'$act' | grep noor.haddad | grep core.project.archive | grep -q 'via macros.run' && grep '2026-12-03T15:52' <<<'$act' | grep ilse.varga | grep -q macros.run"
runs=$(sql "SELECT a.at, u.email, a.action, coalesce(a.via, ''), p.key, p.archived_by IS NOT NULL FROM activity_events a JOIN directory.users u ON u.id = a.actor_id JOIN workspaces w ON w.id = a.workspace_id LEFT JOIN projects p ON a.entity = 'project' AND p.id::text = a.entity_id WHERE w.slug = 'meridian' AND a.at >= '2026-12-03 15:00' AND a.at < '2026-12-03 16:00' ORDER BY a.at, a.id")
echo "$runs" | sed 's/^/    15:00-16:00: /'
check "the session behind the 15:31 run is Noor's (access_log)" test "$(sql "SELECT u.email FROM access_log l JOIN directory.users u ON u.id = l.user_id WHERE l.path = '/api/w/meridian/cmd/macros.run' AND l.at BETWEEN '2026-12-03 15:31:00' AND '2026-12-03 15:31:10'")" = noor.haddad@meridianhealth.example
check "her settings changes, in the legacy form" bash -c "grep noor.haddad <<<'$act' | grep -q 'legacy_setting meridian archive.block_open_tasks'"
check "the activity log has no event for the demotion" bash -c "! grep -q 'members.role' <<<'$act'"
check "the roles runbook says the directory sync writes memberships" grep -q "writes \`memberships\` itself" docs/runbooks/roles-and-permissions.md
finish WD-08
