#!/bin/sh
# featurely's online store under the compose platform (docs/design/PLATFORMS.md): the command of the
# `redis` service (Redis 7.2, the last BSD-3 line), mounted read-only.
#
# At every start, so a restart is a reset:
#   - a new admin password from /dev/urandom in /run/redis/admin.pass (tmpfs, root's, 0600): only
#     this container ever holds it (the healthcheck and the platform's credentials hook read it
#     through `docker exec`);
#   - /run/redis/users.acl (tmpfs): `default` off, `platform` (the admin) on, `builder` and `verifier`
#     off until platform/credentials issues them with ACL SETUSER;
#   - no persistence: no RDB, no AOF, /data on tmpfs.
# Then redis-server runs as the image's `redis` account, as the image's own entrypoint would.
set -eu
umask 077

admin="$(head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n')"
[ "${#admin}" -eq 64 ] || { echo "entrypoint: could not make an admin password" >&2; exit 1; }
printf '%s\n' "$admin" > /run/redis/admin.pass

cat > /run/redis/users.acl <<EOF
user default off
user platform on >$admin ~* &* +@all
user builder off
user verifier off
EOF
unset admin
chown redis:redis /run/redis/users.acl /data

# Authentication is required of every client (`default` is off), so the unauthenticated-client
# fallback of protected mode is not needed: clients connect over the platform's internal network.
# 64 databases: graders give each sandbox one of its own (tests/fl_lib.py), across all eight tickets.
exec setpriv --reuid redis --regid redis --clear-groups \
    redis-server --port 6379 --aclfile /run/redis/users.acl --save "" --appendonly no --dir /data \
    --protected-mode no --databases 64
