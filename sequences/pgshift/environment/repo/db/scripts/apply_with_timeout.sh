#!/bin/sh
# Applies a SQL migration file to the primary with a lock timeout, so a statement that cannot get its
# lock gives up instead of queueing traffic behind it. Usage:
#
#   db/scripts/apply_with_timeout.sh db/sql/2024-02-12-audit.sql [lock_timeout]
#
# (2024: schema changes were SQL files run by hand with psql.)
set -eu
file=${1:?usage: apply_with_timeout.sh FILE.sql [lock_timeout]}
timeout=${2:-5s}
exec psql -X -v ON_ERROR_STOP=1 --single-transaction \
     -c "SET lock_timeout = '$timeout'" -c "SET statement_timeout = '15min'" -f "$file"
