#!/bin/bash
# db start (as root): refuse a snapshot written by other binaries, then restore production onto
# the tmpfs PGDATA and run the image entrypoint, which skips initdb (SEQUENCE.md 2.1).
set -euo pipefail
up() { awk '{printf "%d", $1 * 1000}' /proc/uptime; }
t0=$(up)
have="server=$(postgres --version)
arch=$(uname -m)
glibc=$(ldd --version | sed -n 1p)"
if [ "$have" != "$(cat /opt/cdc-production/production.meta)" ]; then
  echo "cdc-start: refusing: this image is not the one that wrote the snapshot:" >&2
  diff <(echo "$have") /opt/cdc-production/production.meta >&2 || true
  exit 1
fi
find "$PGDATA" -mindepth 1 -delete
tar -C "$PGDATA" --zstd -xf /opt/cdc-production/pgdata.tar.zst
chown -R postgres:postgres "$PGDATA" && chmod 0700 "$PGDATA"
echo "cdc-start: snapshot unpacked in $(( $(up) - t0 )) ms" >&2
exec docker-entrypoint.sh postgres
