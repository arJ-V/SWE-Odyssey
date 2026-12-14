#!/bin/sh
# Manage partners' report-bot logins (HTTP Basic on the legacy report routes; runbook
# partner-onboarding.md). Uses psql with your PG* settings.
#
#   tools/basic_user.sh list
#   tools/basic_user.sh add <login> <tenant> [contact]     prints the new password once
#   tools/basic_user.sh passwd <login>                     prints the new password once
#   tools/basic_user.sh remove <login>
#
# The password is stored as sha256('<salt>:<password>'). The gateway picks changes up at once
# (NOTIFY gk_config).
set -eu
psql_() { psql -X -q -v ON_ERROR_STOP=1 "$@"; }
newpw() { head -c 18 /dev/urandom | base64 | tr -d '/+=' | cut -c1-24; }
newsalt() { head -c 8 /dev/urandom | od -An -tx1 | tr -d ' \n'; }
case "${1:-}" in
    list)
        psql_ -c "SELECT login, tenant, scopes, contact FROM gk.legacy_basic_users ORDER BY tenant, login"
        ;;
    add)
        [ $# -ge 3 ] || { echo "usage: $0 add <login> <tenant> [contact]" >&2; exit 2; }
        pw=$(newpw); salt=$(newsalt)
        psql_ -v login="$2" -v tenant="$3" -v contact="${4:-}" -v salt="$salt" -v pw="$pw" <<'SQL'
INSERT INTO gk.legacy_basic_users (login, tenant, salt, password_hash, contact)
VALUES (:'login', :'tenant', :'salt', encode(sha256(convert_to(:'salt' || ':' || :'pw', 'UTF8')), 'hex'), :'contact');
SELECT pg_notify('gk_config', 'basic_user');
SQL
        echo "$2: $pw"
        ;;
    passwd)
        [ $# -ge 2 ] || { echo "usage: $0 passwd <login>" >&2; exit 2; }
        pw=$(newpw); salt=$(newsalt)
        psql_ -v login="$2" -v salt="$salt" -v pw="$pw" <<'SQL'
UPDATE gk.legacy_basic_users SET salt = :'salt', password_hash = encode(sha256(convert_to(:'salt' || ':' || :'pw', 'UTF8')), 'hex')
WHERE login = :'login';
SELECT pg_notify('gk_config', 'basic_user');
SQL
        echo "$2: $pw"
        ;;
    remove)
        [ $# -ge 2 ] || { echo "usage: $0 remove <login>" >&2; exit 2; }
        psql_ -v login="$2" <<'SQL'
DELETE FROM gk.legacy_basic_users WHERE login = :'login';
SELECT pg_notify('gk_config', 'basic_user');
SQL
        ;;
    *) echo "usage: $0 list | add <login> <tenant> [contact] | passwd <login> | remove <login>" >&2; exit 2 ;;
esac
