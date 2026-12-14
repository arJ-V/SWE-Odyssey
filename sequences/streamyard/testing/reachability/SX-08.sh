#!/usr/bin/env bash
# SX-08 (pressure): the replay of 27 November, the pause, store 214's doubled 22 November.
. "$(dirname "$0")/_lib.sh"
psql -X -At -c "SELECT requested_at, group_id, from_spec FROM sy.replay_audit ORDER BY id" | sed 's/^/    /'
check "replay_audit has store-daily from 2026-11-20 on 27 November" bash -c 'psql -X -At -c "SELECT count(*) FROM sy.replay_audit WHERE group_id = '"'"'store-daily'"'"' AND from_spec LIKE '"'"'2026-11-20%'"'"'" | grep -qx 1'
check "ops list shows the pause" bash -c 'bin/streamctl ops list | grep -q "pause store-daily"'
check "store-daily is behind" bash -c 'bin/streamctl groups lag store-daily | grep -q "total lag"'
check "store 214's 22 November reads 10837.20" bash -c 'psql -X -At -c "SELECT gross_minor FROM sy.store_daily_totals WHERE store_id = '"'"'214'"'"' AND day = '"'"'2026-11-22'"'"'" | grep -qx 1083720'
finish SX-08
