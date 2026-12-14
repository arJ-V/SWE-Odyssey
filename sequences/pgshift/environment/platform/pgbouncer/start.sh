#!/bin/sh
# PgBouncer's entrypoint: the configuration copied onto the tmpfs and an empty (locked) auth file
# until the platform's credentials hook writes the issued identities there and sends HUP.
set -eu
cp /etc/crateline-pgbouncer/pgbouncer.ini /run/pgbouncer/pgbouncer.ini
: > /run/pgbouncer/userlist.txt
chmod 600 /run/pgbouncer/userlist.txt /run/pgbouncer/pgbouncer.ini
exec /usr/sbin/pgbouncer /run/pgbouncer/pgbouncer.ini
