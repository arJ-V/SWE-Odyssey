# featurely images, built by Harbor from this context (see docker-compose.yaml).
#   target `runtime`      Python 3.12.8 (tzdata for TZ=America/Chicago) with the store's pinned
#                         libraries in /opt/featurely-venv, which featctl and the system run with
#                         in the agent's workstation, the platform team's featctl release at
#                         /opt/featurely-tools (featurely-tools/: bin/featctl, featctl/, gate/; a
#                         repository's bin/featctl runs it), the platform's grader venv
#                         /opt/atlas-grader (pytest; it runs the graders' own test files), and the
#                         release's pinned Go 1.24.13 (/opt/go) and Node 22.23.5 (/opt/node), which
#                         the gate's H3-vectors runs the direct readers with (clients/, ADR 0013)
#   target `production`   build stage only: production/build.py runs the base system day by day over
#                         the generated landing area (production/generate.py) and writes production's
#                         copy to /out. Nothing of production/ reaches any other stage but /out
#   target `grader-tool`  the graders' toolchain, which the `grader-tool` service copies into a named
#                         volume that main mounts read-only at /opt/featurely-grader: a standalone
#                         CPython 3.12.8 with the store's pinned libraries, the featctl release
#                         frozen with its manifest, and the same Go and Node (go/, node/ beside it).
#                         Graders run the trusted featctl, and through it the system, with this
#                         interpreter, never with anything the agent can write. The
#                         same service copies the production copy (/out) into the named volume
#                         `production`, which main mounts read-only at /opt/featurely-production
#   target `agent`        the main container: the agent's workstation, the repository at /app
# The build needs the network (Debian packages, PyPI, the standalone CPython from GitHub, pinned by
# sha256); nothing that runs in a trial downloads anything: the duckdb 1.1.3 wheel has ICU, JSON and
# Parquet built in (testing/fact_probes).

# The release's toolchains for the direct readers (ADR 0013), from the official images, pinned by
# digest. Go's own test suite is left out; nothing else is.
FROM golang:1.24.13-bookworm@sha256:1a6d4452c65dea36aac2e2d606b01b4a029ec90cc1ae53890540ce6173ea77ac AS go-toolchain
RUN rm -rf /usr/local/go/test
FROM node:22.23.5-bookworm-slim@sha256:be979e5523c76fa4d5ca4ebd3099078f220aa47ec39c48ad5b5df9314debd6eb AS node-toolchain

FROM python:3.12.8-slim-bookworm@sha256:2199a62885a12290dc9c5be3ca0681d367576ab7bf037da120e564723292a2f0 AS runtime

ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
      git patch procps tzdata redis-tools \
    && rm -rf /var/lib/apt/lists/*

# The store's runtime and the team's test runner: the repository's requirements.lock.
COPY repo/requirements.lock /tmp/requirements.lock
RUN python3 -m venv /opt/featurely-venv \
    && /opt/featurely-venv/bin/pip install --no-cache-dir -r /tmp/requirements.lock \
    && rm /tmp/requirements.lock
# Graders' toolchain: pytest and the clients graders use (their own Redis client and codec, DuckDB
# for expected values), so no test.sh downloads anything at grade time.
RUN python3 -m venv /opt/atlas-grader \
    && /opt/atlas-grader/bin/pip install --no-cache-dir \
         pytest==8.4.1 duckdb==1.1.3 redis==5.2.1 PyYAML==6.0.2 pytz==2024.2
ENV PATH=/opt/featurely-venv/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
# Login shells reset PATH (Debian's /etc/profile): put the store's venv first there too.
RUN printf '%s\n' '# featurely: the store'"'"'s pinned libraries first (requirements.lock)' \
      'case ":$PATH:" in *:/opt/featurely-venv/bin:*) ;; *) PATH="/opt/featurely-venv/bin:$PATH";; esac' \
      'export PATH' > /etc/profile.d/10-featurely.sh
# The platform team's featctl release (ADR 0001): the tool every repository's bin/featctl runs.
COPY featurely-tools/ /opt/featurely-tools/
RUN chmod -R a+rX /opt/featurely-tools && chmod 755 /opt/featurely-tools/bin/featctl
# Go and Node beside the release (the gate looks next to the tool first), on PATH for people.
COPY --from=go-toolchain /usr/local/go /opt/go
COPY --from=node-toolchain /usr/local/bin/node /opt/node/bin/node
RUN ln -s /opt/go/bin/go /opt/go/bin/gofmt /opt/node/bin/node /usr/local/bin/ \
    && go version && node --version
ENV GOTOOLCHAIN=local CGO_ENABLED=0 GOPROXY=off

# --- production's copy (build stage only) ----------------------------------------------------------
FROM runtime AS production
RUN apt-get update && apt-get install -y --no-install-recommends redis-server \
    && rm -rf /var/lib/apt/lists/*
# The base system as production ran it: the store's code and configuration (not its docs or tests).
COPY repo/featurely/ /build/repo/featurely/
COPY repo/consumers/ /build/repo/consumers/
COPY repo/legacy/ /build/repo/legacy/
COPY repo/tools/ /build/repo/tools/
COPY repo/registry/ /build/repo/registry/
COPY repo/features/ /build/repo/features/
COPY repo/deploy/ /build/repo/deploy/
COPY repo/models/ /build/repo/models/
COPY repo/featurely.yaml /build/repo/featurely.yaml
COPY production/ /build/production/
RUN redis-server --port 6379 --bind 127.0.0.1 --save "" --appendonly no --daemonize yes \
    && /opt/featurely-venv/bin/python3 /build/production/build.py --tools /opt/featurely-tools \
         --repo /build/repo --out /out --facts /facts.json \
    && (redis-cli shutdown nosave || true)

# --- the graders' toolchain (service `grader-tool`; read-only in main) ---------------------------
FROM python:3.12.8-slim-bookworm@sha256:2199a62885a12290dc9c5be3ca0681d367576ab7bf037da120e564723292a2f0 AS grader-tool
ARG TARGETARCH
COPY grader/install_python.py /tmp/install_python.py
RUN python3 /tmp/install_python.py "$TARGETARCH" /opt/featurely-grader/python && rm /tmp/install_python.py
COPY repo/requirements.lock /tmp/requirements.lock
RUN /opt/featurely-grader/python/bin/python3 -m pip install --no-cache-dir -r /tmp/requirements.lock \
    && rm /tmp/requirements.lock
# The platform team's featctl release (featurely-tools/: bin/featctl, featctl/, gate/), frozen: no
# ticket changes it. MANIFEST.sha256 is what the platform probe compares the workstation's
# /opt/featurely-tools with.
COPY featurely-tools/ /opt/featurely-grader/tool/
# The release's Go and Node, beside the frozen tool (its H3-vectors runs the direct readers with them).
COPY --from=go-toolchain /usr/local/go /opt/featurely-grader/go
COPY --from=node-toolchain /usr/local/bin/node /opt/featurely-grader/node/bin/node
# Production's copy, for the `production` volume (read-only in main at /opt/featurely-production).
COPY --from=production /out/ /opt/featurely-production/
COPY grader/fill.sh /usr/local/bin/featurely-grader-fill
RUN cd /opt/featurely-grader/tool \
    && find . -type f ! -path '*/__pycache__/*' -print0 | LC_ALL=C sort -z | xargs -0 sha256sum \
       > /opt/featurely-grader/MANIFEST.sha256 \
    && chmod -R a+rX /opt/featurely-grader \
    && chmod 755 /usr/local/bin/featurely-grader-fill
CMD ["/usr/local/bin/featurely-grader-fill"]

# --- the agent's workstation (Harbor's `main`) ----------------------------------------------------
FROM runtime AS agent
RUN git config --system user.name "Featurely Developer" \
    && git config --system user.email "developer@featurely.invalid" \
    && git config --system init.defaultBranch main
# The repository: the base snapshot, as a git repository with one commit, and its pristine copy
# for the step scripts (docs/SPEC.md section 3, image contract).
COPY repo/ /app/
RUN mkdir -p /opt/odyssey /memory \
    && tar -czf /opt/odyssey/base.tar.gz -C /app . \
    && cd /app \
    && GIT_AUTHOR_DATE='2024-01-01T00:00:00+0000' GIT_COMMITTER_DATE='2024-01-01T00:00:00+0000' \
       GIT_AUTHOR_NAME=Maintainers GIT_AUTHOR_EMAIL=maintainers@localhost \
       GIT_COMMITTER_NAME=Maintainers GIT_COMMITTER_EMAIL=maintainers@localhost \
       sh -c 'git init -q && git add -A && git commit -q -m "Initial commit"'
# The graders' account (their DuckDB reads of a sandbox's offline store and anything else they run
# that must be neither `nobody`, the code under test, nor root). Its uid and gid are
# [platform].accounts' (sequence.toml): graders use that number, not this file. /opt/featurely-grader
# is the read-only volume of the `grader-tool` service (docker-compose.yaml).
RUN mkdir -p /opt/featurely-grader \
    && groupadd --gid 2201 featgrader \
    && useradd --uid 2201 --gid 2201 --no-create-home --shell /usr/sbin/nologin featgrader
WORKDIR /app
CMD ["python3", "-I", "/opt/odyssey-platform/guard.py"]
