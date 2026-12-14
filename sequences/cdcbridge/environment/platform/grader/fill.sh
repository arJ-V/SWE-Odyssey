#!/bin/sh
# platform-data: copy the production warehouse and the graders' toolchain into the volumes main
# mounts read-only, then report healthy. Never reset; nothing in a trial writes the volumes.
set -eu
for pair in /srv/cdc-production:/fill/cdc-production /opt/cdc-grader:/fill/cdc-grader; do
  src=${pair%%:*}; dst=${pair#*:}
  if [ ! -f "$dst/.ready" ]; then
    rm -rf "$dst"/* "$dst"/.ready 2>/dev/null || true
    cp -a "$src"/. "$dst"/
    touch "$dst/.ready"
  fi
done
exec sleep infinity
