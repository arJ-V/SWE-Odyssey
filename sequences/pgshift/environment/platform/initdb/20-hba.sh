#!/bin/sh
# pg_hba for the primary: the superuser over the local socket only (docker exec from the reset
# controller), physical replication from `replicator` without a password on the internal network
# (the replica rebuilds itself at every start before any identity exists), passwords for everything
# else. The replica copies this file with its base backup.
set -eu
cat > "$PGDATA/pg_hba.conf" <<'HBA'
local   all          postgres                trust
local   all          all                     reject
host    replication  replicator  all         trust
host    all          replicator  all         reject
host    all          postgres    all         reject
host    all          all         all         scram-sha-256
HBA
