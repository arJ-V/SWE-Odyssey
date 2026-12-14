# The compose platform's reset controller (scripts/atlas/templates/compose/odyssey-platform/,
# copied into every compiled task by scripts/atlas/compile_atlas.py). Python and a static Docker
# CLI, nothing else; it runs with no network and reaches the trial only through the Docker socket
# and its two volumes (controller.py).
FROM docker:28.5.2-cli@sha256:625d9431a9f54c5a2bc90f24f0e1c3d55b1349fd857dd85035f98c2c9acbdd4d AS docker-cli

FROM python:3.11-slim@sha256:07d4824036af339fa1b6ef769cc99d9c10a141769538b52b3b597c84f7a7b535
COPY --from=docker-cli /usr/local/bin/docker /usr/local/bin/docker
COPY controller.py /opt/odyssey-controller/controller.py
# For the sequence's credentials hook: write a file into a service, signal it to reload.
COPY odyssey-service /usr/local/bin/odyssey-service
CMD ["python3", "-u", "/opt/odyssey-controller/controller.py"]
