#!/bin/sh
# Pull a report the way a partner's report bot does (runbook partner-onboarding.md): HTTP Basic on
# the legacy report route. Report names may contain "/", which goes encoded (Q3%2F2026).
#
#   PARTNER_PASSWORD=... tools/partner_report.sh <login> <report name> [export]
set -eu
[ $# -ge 2 ] || { echo "usage: PARTNER_PASSWORD=... $0 <login> <report name> [export]" >&2; exit 2; }
login=$1
name=$(printf '%s' "$2" | sed 's|/|%2F|g; s| |%20|g')
kind=reports
[ "${3:-}" = export ] && kind=export
curl -sS -u "$login:${PARTNER_PASSWORD:?set PARTNER_PASSWORD}" -w '\nHTTP %{http_code}\n' \
    "${GK_GATEWAY_URL:-http://127.0.0.1:8080}/legacy/$kind/$name"
