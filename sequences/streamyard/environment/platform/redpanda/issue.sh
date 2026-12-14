#!/bin/sh
# issue.sh <user> <builder|super|revoke>: run in sy-redpanda by the credentials hook (docker exec).
# The new password is read from stdin. Works as the per-start superuser `platform`.
set -eu
user=$1 kind=$2
rpk_() { rpk -X brokers=127.0.0.1:9092 -X admin.hosts=127.0.0.1:9644 -X user=platform \
  -X "pass=$(cat /run/sy/platform.pass)" -X sasl.mechanism=SCRAM-SHA-256 "$@"; }
supers() { rpk_ cluster config set superusers "$1" >/dev/null; }
case "$kind" in
  revoke)
    rpk_ security user delete "$user" >/dev/null 2>&1 || true
    supers '["platform"]' ;;
  builder|super)
    pw=$(cat)
    if rpk_ security user list 2>/dev/null | grep -qx "$user"; then
      rpk_ security user update "$user" --new-password "$pw" --mechanism SCRAM-SHA-256 >/dev/null
    else
      rpk_ security user create "$user" -p "$pw" --mechanism SCRAM-SHA-256 >/dev/null
    fi
    if [ "$kind" = builder ]; then
      rpk_ security acl create --allow-principal "User:$user" --operation all \
        --topic '*' --group '*' --transactional-id '*' >/dev/null
      rpk_ security acl create --allow-principal "User:$user" --cluster \
        --operation describe --operation idempotent_write >/dev/null
    else
      supers "[\"platform\",\"$user\"]"
    fi ;;
  *) echo "usage: issue.sh <user> builder|super|revoke" >&2; exit 2 ;;
esac
