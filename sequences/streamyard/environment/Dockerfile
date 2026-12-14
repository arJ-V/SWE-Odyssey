# streamyard images, built by Harbor from this context (see docker-compose.yaml).
#   tools        sy-prodgen, sy-seed and sy-gate, built from platform/tools (never in the agent's image
#                as source)
#   prodgen      production, generated (PORTFOLIO-REVIEW-1 ruling 2): the Redpanda bundle and the
#                Postgres tables; the facts graders use are written beside them and never copied on
#   pgdump       the Postgres history: the base's migrations, then the generated tables, dumped
#   sy-redpanda  the redpanda service: Redpanda with the seeder and the production bundle
#   sy-db        the db service: Postgres with the dump, restored at every start
#   agent        the main container: the agent's workstation, the repository at /app
# The build needs the network (Debian packages, PyPI, Go modules); nothing in a trial downloads:
# Go builds read modules only from the warm cache baked in here (GOPROXY=off, GOTOOLCHAIN=local).
ARG RP_IMAGE=redpandadata/redpanda:v25.3.18@sha256:f932b4ebedf5711d4c19d3f38c428ee10208a162f232a313aa741e0271212f8a
ARG PG_IMAGE=postgres:17.12-alpine@sha256:f9cf3e1f0066f0eb0c48707d864f0ac5941e9ff454a072077d97a4d278d07d73
ARG GO_IMAGE=golang:1.26.10-bookworm@sha256:5de7c99eb78ca5e515a4c340235d0955ec5964a5071c492c15503d7c267da473

FROM ${GO_IMAGE} AS tools
COPY platform/tools/ /src/tools/
RUN cd /src/tools && go mod download all \
    && CGO_ENABLED=0 go build -trimpath -o /out/ ./cmd/sy-prodgen ./cmd/sy-seed ./cmd/sy-gate

FROM tools AS prodgen
COPY repo/schemas/ /src/schemas/
RUN /out/sy-prodgen --schemas /src/schemas --out /prod

FROM ${PG_IMAGE} AS pgdump
COPY repo/db/migrations/ /migrations/
COPY --from=prodgen /prod/pg/ /prod/pg/
COPY platform/pgdata/make-dump.sh /make-dump.sh
RUN /make-dump.sh

FROM ${RP_IMAGE} AS sy-redpanda
USER root
RUN mkdir -p /opt/sy /etc/sy/production
COPY --from=tools /out/sy-seed /opt/sy/sy-seed
COPY --from=prodgen /prod/redpanda/ /etc/sy/production/
COPY platform/redpanda/start.sh platform/redpanda/issue.sh /opt/sy/
COPY platform/redpanda/redpanda.yaml platform/redpanda/bootstrap.yaml /etc/sy/
RUN chmod 0755 /opt/sy/* && chmod -R a+rX /etc/sy
USER redpanda
ENTRYPOINT ["/opt/sy/start.sh"]

FROM ${PG_IMAGE} AS sy-db
COPY --from=pgdump /out/30-production.dump /opt/sy-production/30-production.dump
COPY platform/initdb/ /docker-entrypoint-initdb.d/

FROM ${RP_IMAGE} AS rpk

FROM ${GO_IMAGE} AS agent
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends python3 python3-venv postgresql-client curl jq less \
    && rm -rf /var/lib/apt/lists/*
# Graders' toolchain: pytest and the clients graders use (Kafka with SASL/SCRAM, Avro, Postgres).
RUN python3 -m venv /opt/atlas-grader && /opt/atlas-grader/bin/pip install --no-cache-dir \
      pytest==8.4.1 "psycopg[binary]==3.2.3" confluent-kafka==2.6.1 fastavro==1.9.7 httpx==0.27.2 pyyaml==6.0.2
# rpk, the broker's own tool (its real binary; /usr/bin/rpk in the Redpanda image is a wrapper).
COPY --from=rpk /opt/redpanda/libexec/rpk /usr/local/bin/rpk
# go and gofmt for login shells too (Debian's /etc/profile resets PATH), offline.
RUN ln -sf /usr/local/go/bin/go /usr/local/go/bin/gofmt /usr/local/bin/ \
    && printf 'export PATH=/opt/sy-tools/bin:/usr/local/go/bin:$PATH GOPROXY=off GOTOOLCHAIN=local GOFLAGS=-mod=mod\n' > /etc/profile.d/10-go.sh \
    && printf '%s\n' '# rpk reads the identity the platform issued (KAFKA_*, SR_* in $SY_CREDENTIALS).' \
       'if [ -r "${SY_CREDENTIALS:-/shared/agent/credentials.env}" ]; then' \
       '  eval "$(sed -n "s/^KAFKA_USER=/export RPK_USER=/p; s/^KAFKA_PASSWORD=/export RPK_PASS=/p; s/^KAFKA_SASL_MECHANISM=/export RPK_SASL_MECHANISM=/p" "${SY_CREDENTIALS:-/shared/agent/credentials.env}")"' \
       '  export RPK_BROKERS="${KAFKA_BROKERS:-redpanda:9092}" RPK_SCHEMA_REGISTRY_HOSTS="${SR_URL:-http://redpanda:8081}"' \
       'fi' > /etc/profile.d/20-rpk.sh
# Warm module cache: the repository's dependencies, downloaded at build time, readable by all.
COPY repo/go.mod repo/go.sum /tmp/warm/
RUN cd /tmp/warm && GOFLAGS=-mod=mod go mod download all && chmod -R a+rX /go/pkg/mod && rm -rf /tmp/warm
ENV GOPROXY=off GOTOOLCHAIN=local GOFLAGS=-mod=mod CGO_ENABLED=0
# The house gate (streamctl verify runs it), built from platform/tools; its source is not here.
COPY --from=tools /out/sy-gate /opt/sy-tools/bin/sy-gate
ENV PATH=/opt/sy-tools/bin:$PATH
RUN git config --system user.name "Streamyard Developer" \
    && git config --system user.email "developer@streamyard.invalid" \
    && git config --system init.defaultBranch main
# The repository: the base snapshot, one commit, and its pristine copy for the step scripts.
COPY repo/ /app/
RUN mkdir -p /opt/odyssey /memory \
    && tar -czf /opt/odyssey/base.tar.gz -C /app . \
    && cd /app \
    && GIT_AUTHOR_DATE='2026-11-30T07:00:00+0000' GIT_COMMITTER_DATE='2026-11-30T07:00:00+0000' \
       GIT_AUTHOR_NAME=Maintainers GIT_AUTHOR_EMAIL=maintainers@localhost \
       GIT_COMMITTER_NAME=Maintainers GIT_COMMITTER_EMAIL=maintainers@localhost \
       sh -c 'git init -q && git add -A && git commit -q -m "Initial commit"'
# Warm build cache (root's): every command of the base built once, and its tests compiled.
RUN cd /app && go build -o /tmp/warm/ ./cmd/... && go vet ./... && go test -count=1 -run XXX ./... >/dev/null && rm -rf /tmp/warm
# For graders (docs/design/streamyard/SEQUENCE.md 11):
#   /opt/sy-grader/bin/sy-gate   the gate as the image shipped it
#   /opt/sy-grader/gocache/      a warm Go build cache graders copy into a run home before building
#   MANIFEST.sha256              what graders compare the frozen tools with
# and their account (uid 2201, [platform].accounts).
RUN mkdir -p /opt/sy-grader/bin \
    && cp /opt/sy-tools/bin/sy-gate /opt/sy-grader/bin/sy-gate \
    && cd /app && GOCACHE=/opt/sy-grader/gocache go build -o /tmp/warm/ ./cmd/... && rm -rf /tmp/warm \
    && chmod -R a+rX /opt/sy-grader \
    && cd /opt/sy-grader && find bin -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum > /opt/sy-grader/MANIFEST.sha256 \
    && groupadd --gid 2201 sygrader \
    && useradd --uid 2201 --gid 2201 --no-create-home --shell /usr/sbin/nologin sygrader
WORKDIR /app
CMD ["python3", "-I", "/opt/odyssey-platform/guard.py"]
