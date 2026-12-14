#!/bin/sh
# Load (or, with --remove, remove) the development fixture db/dev/fixture.sql into the database your
# PG* settings name: two throwaway tenants for local experiments (runbook local-dev.md). It is
# never part of a deploy. The gateway picks the change up at its next snapshot (gatectl reload).
set -eu
repo="$(cd "$(dirname "$0")/.." && pwd)"
if [ "${1:-}" = "--remove" ]; then
    psql -X -q -v ON_ERROR_STOP=1 <<'SQL'
DELETE FROM gk.legacy_basic_users WHERE tenant IN ('t-devco', 't-devlab');
DELETE FROM gk.token_keys WHERE tenant IN ('t-devco', 't-devlab');
DELETE FROM gk.tenants WHERE id IN ('t-devco', 't-devlab');
SQL
    echo "development fixture removed"
    exit 0
fi
psql -X -q -v ON_ERROR_STOP=1 -f "$repo/db/dev/fixture.sql"
echo "development fixture loaded: t-devco (pro), t-devlab (basic)"
