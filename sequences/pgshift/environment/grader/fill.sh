#!/bin/sh
# The grader-tool service's command (docker-compose.yaml): copy the graders' toolchain, built into this
# image, into the named volumes that main mounts read-only at the same paths, then stay up. Nothing
# else writes the volumes, so they are never reset.
#   /opt/pgshift-grader   Ruby's own Prism (vendor/prism/lib) for the trusted shiftctl, a warm bootsnap
#                         cache of the gems, MANIFEST.sha256
#   /opt/pgshift-prev     the previous version's frozen gems (bundle/) for the start lockfile,
#                         MANIFEST.sha256
set -eu
for pair in /opt/pgshift-prev:/srv/prev /opt/pgshift-grader:/srv/grader; do
    src=${pair%%:*}
    dst=${pair#*:}
    find "$dst" -mindepth 1 -maxdepth 1 -exec rm -rf {} +
    cp -a "$src/." "$dst/"
done
touch /srv/grader/.ready
exec sleep infinity
