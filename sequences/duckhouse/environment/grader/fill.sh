#!/bin/sh
# The platform-data service's command (docker-compose.yaml): copy the vendors' drops, finance's close,
# production's warehouse and the graders' toolchain, built into this image, into the named volumes `drops`,
# `finance-close`, `warehouse-prod` and `dh-grader`, which main mounts read-only at the same paths; then stay up. Nothing else writes the
# volumes, so they are never reset. /opt/dh-grader/.ready is written last: the healthcheck waits for it.
set -eu
for pair in /srv/drops:/fill/drops /srv/finance-close:/fill/finance-close /srv/warehouse-prod:/fill/warehouse-prod \
            /opt/dh-grader:/fill/dh-grader; do
    source=${pair%%:*}
    target=${pair#*:}
    find "$target" -mindepth 1 -maxdepth 1 -exec rm -rf {} +
    cp -a "$source/." "$target/"
done
touch /fill/dh-grader/.ready
exec sleep infinity
