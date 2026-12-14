#!/bin/sh
# The grader-tool service's command (docker-compose.yaml): copy the graders' toolchain, built into
# this image at /opt/gk-grader, into the named volume `gk-grader`, which main mounts read-only at the
# same path, then stay up. Nothing else writes the volume, so it is never reset.
set -eu
target=/srv/gk-grader
find "$target" -mindepth 1 -maxdepth 1 -exec rm -rf {} +
cp -a /opt/gk-grader/. "$target/"
touch "$target/.ready"
exec sleep infinity
