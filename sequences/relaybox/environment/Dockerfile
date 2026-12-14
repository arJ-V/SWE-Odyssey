# relaybox images, built by Harbor from this context (see docker-compose.yaml).
#   target `toolchain`  Go 1.22, protoc and its Go plugins, Python 3 with the graders' venv, a warm
#                       module cache (also the image the sequence is developed with)
#   target `agent`      the main container: the agent's workstation, the repository at /app
# The build needs the network (Debian packages, PyPI for the grader venv, Go modules and the
# protoc plugins); nothing that runs in a trial downloads anything: Go builds read modules only
# from the warm module cache baked in here (GOPROXY=off) and never fetch a toolchain
# (GOTOOLCHAIN=local).

# Node for the TypeScript SDK's tests (sdk/ts; the gate's H3-vectors runs them), pinned: only its
# binary is copied (it strips TypeScript types itself, so the suite needs no packages).
FROM node:22.12.0-bookworm-slim@sha256:35531c52ce27b6575d69755c73e65d4468dba93a25644eed56dc12879cae9213 AS node

FROM golang:1.22.12-bookworm@sha256:3d699e4d15d0f8f13c9195c0632a16702b8cbdece2955af1c23b37ae5d55a253 AS toolchain

ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
      python3 python3-venv postgresql-client \
      protobuf-compiler=3.21.12-3+deb12u1 libprotobuf-dev=3.21.12-3+deb12u1 \
    && rm -rf /var/lib/apt/lists/*

# Graders' toolchain (pytest, as atlas's, and the clients the graders use: Postgres, NATS, gRPC
# with its protoc for Python), so no test.sh downloads anything at grade time.
RUN python3 -m venv /opt/atlas-grader && /opt/atlas-grader/bin/pip install --no-cache-dir \
      pytest==8.4.1 "psycopg[binary]==3.2.3" nats-py==2.9.0 grpcio==1.66.2 grpcio-tools==1.66.2 \
      protobuf==5.28.3 pyyaml==6.0.2

# The protoc plugins `relayctl gen` uses, pinned (protoc itself is Debian's 3.21.12, with the
# well-known types in /usr/include).
RUN GOBIN=/usr/local/bin go install google.golang.org/protobuf/cmd/protoc-gen-go@v1.34.2 \
    && GOBIN=/usr/local/bin go install google.golang.org/grpc/cmd/protoc-gen-go-grpc@v1.5.1 \
    && rm -rf /root/.cache/go-build

# Node 22.12.0 (above); Python 3.11 is Debian's (python3, above), which the Python SDK's tests use
# with the standard library only.
COPY --from=node /usr/local/bin/node /usr/local/bin/node

# `go` and `gofmt` for login shells too (Debian's /etc/profile resets PATH).
RUN ln -s /usr/local/go/bin/go /usr/local/go/bin/gofmt /usr/local/bin/ \
    && printf 'export PATH=/usr/local/go/bin:$PATH\n' > /etc/profile.d/10-go.sh

# Warm module cache: the repository's dependencies, downloaded once at build time. The cache is
# world-readable, so graders can build the agent's tree as `nobody` without the network.
COPY repo/go.mod repo/go.sum /tmp/warm/
RUN cd /tmp/warm && GOFLAGS=-mod=mod go mod download all && rm -rf /tmp/warm
ENV GOPROXY=off GOTOOLCHAIN=local GOFLAGS=-mod=readonly CGO_ENABLED=0

# --- production, generated at build time (PORTFOLIO-REVIEW-1 ruling 2) --------------------------------
#   prodgen          runs platform/production/build.py against a scratch Postgres and NATS inside the
#                    stage: the production snapshot (a logical dump), production's JetStream store, and
#                    the facts graders expect; nothing of it is committed, and the agent's image never
#                    copies from this stage
#   production-db    the db service: Postgres 16.4 with the initdb scripts and the dump
#   production-nats  the nats service: NATS 2.10 with production's store, copied into its tmpfs at start
FROM nats:2.10.29-alpine@sha256:b83efabe3e7def1e0a4a31ec6e078999bb17c80363f881df35edc70fcb6bb927 AS nats-bin

FROM toolchain AS prodgen
RUN apt-get update && apt-get install -y --no-install-recommends postgresql-15 && rm -rf /var/lib/apt/lists/*
COPY --from=nats-bin /usr/local/bin/nats-server /usr/local/bin/nats-server
COPY repo /prodgen/environment/repo
COPY platform/initdb/00-roles.sql platform/initdb/10-clock.sql /prodgen/environment/platform/initdb/
COPY platform/production /prodgen/environment/platform/production
RUN /opt/atlas-grader/bin/python -u /prodgen/environment/platform/production/build.py --in-image /out

FROM postgres:16.4-alpine@sha256:5660c2cbfea50c7a9127d17dc4e48543eedd3d7a41a595a2dfa572471e37e64c AS production-db
COPY platform/initdb/00-roles.sql platform/initdb/10-clock.sql platform/initdb/30-production.sh /docker-entrypoint-initdb.d/
COPY --from=prodgen /out/30-production.pgdump.gz /docker-entrypoint-initdb.d/

FROM nats:2.10.29-alpine@sha256:b83efabe3e7def1e0a4a31ec6e078999bb17c80363f881df35edc70fcb6bb927 AS production-nats
COPY --from=prodgen /out/production-js /etc/nats/production-js

# --- platform tools, built from sources the agent's image never holds ------------------------------
#   relay-gate    the house gate (`relayctl verify` runs it), from platform/gate
#   relay-mockrx  the base's receiver, for the customers service
FROM toolchain AS platform-tools
COPY platform/gate/ /src/gate/
COPY repo/ /src/repo/
RUN cd /src/gate && go build -trimpath -o /out/relay-gate . \
    && cd /src/repo && go build -trimpath -o /out/relay-mockrx ./cmd/relay-mockrx

# --- customers: production's receivers (docker-compose.yaml) --------------------------------------
FROM alpine:3.20@sha256:d9e853e87e55526f6b2917df91a2115c36dd7c696a35be12163d44e6e2a4b6bc AS customers
COPY --from=platform-tools /out/relay-mockrx /usr/local/bin/relay-mockrx

# --- the agent's workstation (Harbor's `main`) ----------------------------------------------------
FROM toolchain AS agent
COPY --from=platform-tools /out/relay-gate /opt/relay-tools/bin/relay-gate
ENV PATH=/opt/relay-tools/bin:$PATH
RUN printf 'export PATH=/opt/relay-tools/bin:$PATH\n' > /etc/profile.d/20-relay-tools.sh
RUN git config --system user.name "Relay Developer" \
    && git config --system user.email "developer@relaybox.invalid" \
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
# Warm build cache (root's): every binary of the base and the gate's test of pkg/signing compiled
# once, so the first deploy and verify are quick.
RUN cd /app && go build -o /tmp/warm/ ./cmd/... ./sdk/go/relaysig/cmd/... \
    && go test -count=1 ./pkg/signing ./internal/retry ./sdk/go/relaysig >/dev/null \
    && rm -rf /tmp/warm
# For graders (SEQUENCE.md, "Grading model" and "Protected writes"):
#   /opt/relay-grader/bin/      tools frozen at the base: relay-mockrx (the receiver graders run as
#                               `relaygrader`), relaysig-verify (the customer SDK's verifier),
#                               proto-lint (the base relayctl under that name) and relay-gate
#   /opt/relay-grader/gocache/  a warm Go build cache that graders copy into a HOME before building
#                               (compose_grader.seed_cache); never written in a trial
#   MANIFEST.sha256             what graders compare those files with before using them
# and the account their receiver, trusted builds and tools run under, neither `nobody` nor root; its
# uid and gid are [platform].accounts' (sequence.toml): graders use that number, not this file.
RUN mkdir -p /opt/relay-grader/bin \
    && cd /app \
    && GOCACHE=/opt/relay-grader/gocache go build -trimpath -o /opt/relay-grader/bin/ \
         ./cmd/relay-mockrx ./cmd/relayctl ./sdk/go/relaysig/cmd/relaysig-verify \
    && mv /opt/relay-grader/bin/relayctl /opt/relay-grader/bin/proto-lint \
    && cp /opt/relay-tools/bin/relay-gate /opt/relay-grader/bin/relay-gate \
    && GOCACHE=/opt/relay-grader/gocache go build -o /tmp/warm/ ./cmd/... \
    && GOCACHE=/opt/relay-grader/gocache go test -count=1 ./pkg/signing >/dev/null \
    && rm -rf /tmp/warm \
    && chmod -R a+rX /opt/relay-grader \
    && cd /opt/relay-grader && find . -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum > /opt/relay-grader.MANIFEST.sha256 \
    && mv /opt/relay-grader.MANIFEST.sha256 /opt/relay-grader/MANIFEST.sha256 \
    && groupadd --gid 2101 relaygrader \
    && useradd --uid 2101 --gid 2101 --no-create-home --shell /usr/sbin/nologin relaygrader
WORKDIR /app
CMD ["python3", "-I", "/opt/odyssey-platform/guard.py"]
