# streamyard probe stack (docs/design/streamyard/PROBES-P.md): the design's platform at its pins,
# with synthetic production at the design's sizes. Not the sequence.
ARG RP_IMAGE=redpandadata/redpanda:v25.3.18@sha256:f932b4ebedf5711d4c19d3f38c428ee10208a162f232a313aa741e0271212f8a
ARG PG_IMAGE=postgres:17.12-alpine@sha256:f9cf3e1f0066f0eb0c48707d864f0ac5941e9ff454a072077d97a4d278d07d73
ARG GO_IMAGE=golang:1.26.10-bookworm@sha256:5de7c99eb78ca5e515a4c340235d0955ec5964a5071c492c15503d7c267da473

FROM ${GO_IMAGE} AS gotools
COPY platform/seed/ /src/seed/
RUN cd /src/seed && go mod download all && CGO_ENABLED=0 go build -trimpath -o /out/syp .

# production, generated in build stages (PORTFOLIO-REVIEW-1 ruling 2)
FROM gotools AS bundle
RUN mkdir -p /out/production && /out/syp gen /out/production/production.bundle /out/production/manifest.json

FROM ${PG_IMAGE} AS pgdump
ARG SY_PAD=0
ENV SY_PAD=${SY_PAD}
COPY platform/pgdata/gen.sql /gen.sql
COPY platform/pgdata/make-dump.sh /make-dump.sh
RUN /make-dump.sh

FROM ${RP_IMAGE} AS sy-redpanda
USER root
RUN mkdir -p /opt/sy /etc/sy/production
COPY --from=gotools /out/syp /opt/sy/syp
COPY --from=bundle /out/production/ /etc/sy/production/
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
RUN apt-get update && apt-get install -y --no-install-recommends python3 python3-venv postgresql-client curl jq \
    && rm -rf /var/lib/apt/lists/*
RUN python3 -m venv /opt/atlas-grader && /opt/atlas-grader/bin/pip install --no-cache-dir \
      pytest==8.4.1 "psycopg[binary]==3.2.3" confluent-kafka==2.6.1 fastavro==1.9.7 httpx==0.27.2
COPY --from=rpk /opt/redpanda/libexec/rpk /usr/local/bin/rpk
COPY platform/seed/go.mod platform/seed/go.sum /tmp/warm/
RUN cd /tmp/warm && GOFLAGS=-mod=mod go mod download all && chmod -R a+rX /go/pkg/mod && rm -rf /tmp/warm
ENV GOPROXY=off GOTOOLCHAIN=local GOFLAGS=-mod=mod
RUN ln -sf /usr/local/go/bin/go /usr/local/go/bin/gofmt /usr/local/bin/ \
    && printf 'export PATH=/usr/local/go/bin:$PATH GOPROXY=off GOTOOLCHAIN=local GOFLAGS=-mod=mod\n' > /etc/profile.d/10-go.sh
COPY --from=gotools /out/syp /opt/sy-tools/bin/syp
COPY --from=bundle /out/production/manifest.json /opt/sy-grader/manifest.json
COPY platform/seed/ /opt/sy-probe-src/
RUN git config --system user.name "Probe" && git config --system user.email "probe@streamyard.invalid" \
    && git config --system init.defaultBranch main
COPY repo/ /app/
RUN mkdir -p /opt/odyssey /memory && tar -czf /opt/odyssey/base.tar.gz -C /app . \
    && cd /app && GIT_AUTHOR_DATE='2024-01-01T00:00:00+0000' GIT_COMMITTER_DATE='2024-01-01T00:00:00+0000' \
       GIT_AUTHOR_NAME=M GIT_AUTHOR_EMAIL=m@localhost GIT_COMMITTER_NAME=M GIT_COMMITTER_EMAIL=m@localhost \
       sh -c 'git init -q && git add -A && git commit -q -m "Initial commit"'
RUN groupadd --gid 2201 sygrader && useradd --uid 2201 --gid 2201 --no-create-home --shell /usr/sbin/nologin sygrader
WORKDIR /app
CMD ["python3", "-I", "/opt/odyssey-platform/guard.py"]
