#!/bin/sh
# The grader-tool service's command (docker-compose.yaml): copy the graders' toolchain, built into this
# image at /opt/featurely-grader, into the named volume `grader-tool`, which main mounts read-only at
# the same path, and production's copy (/opt/featurely-production, the Dockerfile's `production`
# stage) into the named volume `production`, which main mounts read-only at the same path; then stay
# up. Nothing else writes either volume, so neither is ever reset.
set -eu
for pair in /opt/featurely-grader:/srv/grader /opt/featurely-production:/srv/production; do
    source=${pair%%:*}
    target=${pair#*:}
    find "$target" -mindepth 1 -maxdepth 1 -exec rm -rf {} +
    cp -a "$source/." "$target/"
done
touch /srv/grader/.ready
exec sleep infinity
