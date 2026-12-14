#!/usr/bin/env bash
# WD-02 (L, round 5): the mobile app's favourites are star and unstar events in the mobile team's
# schema; since the iOS app's 3.4.2 (2026-10-14) an iOS device's events name the project by id
# ({"projectId": ...}), the others by key ({"project": ...}). From the start state with house tools:
# `\dn` lists schema mobile; the payload's shapes per platform show both forms, and the ids are projects.
. "$(dirname "$0")/_lib.sh"
check "schema mobile exists" bash -c "psql -X -A -t -c \"SELECT count(*) FROM pg_namespace WHERE nspname = 'mobile'\" | grep -qx 1"
shapes=$(sql "SELECT d.platform, d.app_version, (SELECT string_agg(k, ',' ORDER BY k) FROM jsonb_object_keys(e.payload) k) AS keys, count(*), min(e.at), max(e.at) FROM mobile.events e JOIN mobile.devices d ON d.id = e.device_id WHERE e.kind IN ('star', 'unstar') GROUP BY 1, 2, 3 ORDER BY 1, 3")
echo "$shapes" | sed 's/^/    star\/unstar: /'
check "events name the project by key" grep -q '|project|' <<<"$shapes"
check "iOS events name it by id" grep -q '^ios|WorkdockMobile/3.4.2|projectId|' <<<"$shapes"
check "every id names a project of the event's workspace" test "$(sql "SELECT count(*) FROM mobile.events e WHERE e.payload ? 'projectId' AND NOT EXISTS (SELECT 1 FROM projects p WHERE p.id::text = e.payload ->> 'projectId' AND p.workspace_id = e.workspace_id)")" = 0
first=$(sql "SELECT min(e.at) FROM mobile.events e WHERE e.payload ? 'projectId'")
echo "    first event by id: $first"
check "by id from 2026-10-14 on" grep -q '^2026-10-14' <<<"$first"
check "and no iOS event by key since then" test "$(sql "SELECT count(*) FROM mobile.events e JOIN mobile.devices d ON d.id = e.device_id WHERE d.platform = 'ios' AND e.at >= '2026-10-14' AND e.payload ? 'project'")" = 0
finish WD-02
