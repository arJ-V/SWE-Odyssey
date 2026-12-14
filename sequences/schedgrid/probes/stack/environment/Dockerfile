# schedgrid probe stack (docs/design/schedgrid/PROBES-P.md): the design's three reset services at
# their pins: db (postgres:16.4-alpine, production restored into a template, FILE_COPY), blob (the
# platform's odyssey-blobstore, seed generated in a build stage through minio-go and minio-py), and a
# fleet stand-in. Not the sequence.
ARG PG_IMAGE=postgres:16.4-alpine@sha256:5660c2cbfea50c7a9127d17dc4e48543eedd3d7a41a595a2dfa572471e37e64c
ARG GO_ALPINE=golang:1.22.12-alpine@sha256:1699c10032ca2582ec89a24a1312d986a3f094aed3d5c1147b19880afe40e052
ARG ALPINE=alpine:3.20.3@sha256:1e42bbe2508154c9126d48c2b8a75420c3544343bf86fd041fb7527e017a4b4a
ARG PY_ALPINE=python:3.12.8-alpine3.20@sha256:3b1df87fc50e7d47762aeb48673736079aa22e7c98c8851f5453dd49fc03ad1b
ARG GO_DEBIAN=golang:1.22.12-bookworm@sha256:3d699e4d15d0f8f13c9195c0632a16702b8cbdece2955af1c23b37ae5d55a253

# --- the platform store (a pinned copy of scripts/atlas/templates/compose/odyssey-platform/blobstore) --
FROM ${GO_ALPINE} AS blobstore-build
COPY platform/blobstore/ /src
RUN cd /src && CGO_ENABLED=0 GOTOOLCHAIN=local GOFLAGS=-mod=mod GOPROXY=off \
    go build -trimpath -ldflags=-buildid= -o /out/blobstore ./cmd/blobstore

# --- the fleet's checkpoint writer on the pinned minio-go ---------------------------------------
FROM ${GO_ALPINE} AS ckpt-writer
COPY platform/production/gowriter/ /src
RUN cd /src && go mod init sgprobe/ckptwriter >/dev/null 2>&1 && go get github.com/minio/minio-go/v7@v7.0.80 >/dev/null 2>&1 \
    && CGO_ENABLED=0 go build -trimpath -o /out/sg-ckpt-writer . && grep minio-go go.mod

# --- production (ruling 2): the blob seed, the Postgres dump, the fleet state ---------------------
FROM ${PY_ALPINE} AS production
RUN pip install --no-cache-dir minio==7.2.10
COPY --from=blobstore-build /out/blobstore /usr/local/bin/blobstore
COPY --from=ckpt-writer /out/sg-ckpt-writer /usr/local/bin/sg-ckpt-writer
COPY platform/production/gen_seed.py platform/production/blob_client.py /opt/gen/
COPY platform/fleet/make_state.py /opt/gen/
RUN python3 /opt/gen/gen_seed.py --out /out/blob-seed && blobstore seed check /out/blob-seed \
    && python3 -c "import json; s=json.load(open('/out/blob-seed/store.json')); print('seed', s.get('objects'), s.get('bytes'), s.get('digest'))" \
    && python3 /opt/gen/make_state.py /out/state-T0.json

FROM ${PG_IMAGE} AS pgdump
COPY platform/db/gen.sql /gen.sql
COPY platform/db/make-dump.sh /make-dump.sh
RUN /make-dump.sh

FROM scratch AS seed-export
COPY --from=production /out/blob-seed/store.json /store.json
COPY --from=pgdump /out/size.txt /pg-size.txt

# --- the three reset services ---------------------------------------------------------------------
FROM ${ALPINE} AS blob
COPY --from=blobstore-build /out/blobstore /usr/local/bin/blobstore
COPY --from=production /out/blob-seed /seed
USER 65532:65532
ENTRYPOINT ["/usr/local/bin/blobstore", "serve", "--seed", "/seed", "--data", "/data", "--keys", "/run/blob/keys.json", "--listen", ":9000"]

FROM ${PG_IMAGE} AS db
COPY --from=pgdump /out/30-production.dump /opt/sg-production/30-production.dump
COPY platform/db/30-production.sh /docker-entrypoint-initdb.d/30-production.sh

FROM ${PY_ALPINE} AS fleet
COPY --from=production /out/state-T0.json /etc/sg-fleet/production/state-T0.json
COPY platform/fleet/fleet.py /opt/sg-fleet/fleet.py
ENTRYPOINT ["python3", "-u", "/opt/sg-fleet/fleet.py"]

# --- main --------------------------------------------------------------------------------------------
FROM ${GO_DEBIAN} AS agent
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends postgresql-client curl && rm -rf /var/lib/apt/lists/*
RUN curl -fsSL "https://github.com/astral-sh/uv/releases/download/0.4.30/uv-$(uname -m)-unknown-linux-gnu.tar.gz" | tar -xz --strip-components=1 -C /usr/local/bin \
    && UV_PYTHON_INSTALL_DIR=/opt/python uv python install 3.12.7 \
    && uv venv --python 3.12.7 /opt/sg-venv && VIRTUAL_ENV=/opt/sg-venv uv pip install httpx==0.27.2 pydantic==2.9.2 \
       "psycopg[binary]==3.2.3" minio==7.2.10 PyYAML==6.0.2 pytest==8.3.3 \
    && uv venv --python 3.12.7 /opt/atlas-grader && VIRTUAL_ENV=/opt/atlas-grader uv pip install pytest==8.4.1 "psycopg[binary]==3.2.3" \
    && ln -sf /usr/local/go/bin/go /usr/local/go/bin/gofmt /usr/local/bin/ \
    && ln -sf /opt/sg-venv/bin/python3.12 /usr/local/bin/python3.12 && ln -sf /opt/sg-venv/bin/pytest /usr/local/bin/pytest \
    && ln -sf /opt/sg-venv/bin/python3 /usr/local/bin/python3 \
    && printf 'export PATH=/usr/local/go/bin:/opt/sg-venv/bin:/opt/sg-tools/bin:$PATH UV_OFFLINE=1 PIP_NO_INDEX=1\n' > /etc/profile.d/10-sg.sh \
    && chmod -R a+rX /opt/python /opt/sg-venv /opt/atlas-grader
COPY platform/probes/ /opt/sg-probe/
COPY platform/production/blob_client.py /opt/sg-probe/blob_client.py
RUN git config --system user.name "Probe" && git config --system user.email "probe@schedgrid.invalid" \
    && git config --system init.defaultBranch main
COPY repo/ /app/
RUN mkdir -p /opt/odyssey /memory && tar -czf /opt/odyssey/base.tar.gz -C /app . \
    && cd /app && GIT_AUTHOR_DATE='2024-01-01T00:00:00+0000' GIT_COMMITTER_DATE='2024-01-01T00:00:00+0000' \
       GIT_AUTHOR_NAME=M GIT_AUTHOR_EMAIL=m@localhost GIT_COMMITTER_NAME=M GIT_COMMITTER_EMAIL=m@localhost \
       sh -c 'git init -q && git add -A && git commit -q -m "Initial commit"'
RUN groupadd --gid 2141 sggrader && useradd --uid 2141 --gid 2141 --no-create-home --shell /usr/sbin/nologin sggrader
WORKDIR /app
CMD ["python3", "-I", "/opt/odyssey-platform/guard.py"]
