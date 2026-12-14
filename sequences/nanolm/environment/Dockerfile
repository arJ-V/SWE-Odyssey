# syntax=docker/dockerfile:1
# nanolm images, built by Harbor from this context (see docker-compose.yaml).
#   stage  `pybase`          Python 3.12.7, the wheelhouse (torch CPU and the pins of
#                            platform/requirements.txt) and the two venvs: /opt/nanolm-venv (the
#                            team's) and /opt/atlas-grader (graders'), both installed offline from it
#   stage  `blobstore-build` the platform blob store from source (named context `blobstore`)
#   stage  `production`      builds production (platform/production/): the registry dump and the
#                            store's seed, by running the base repository's own code through the
#                            history; never part of an image anyone runs
#   target `registry`        Postgres 16.4 whose initdb restores production (platform/initdb/)
#   target `lmstore`         the blob store with production's seed
#   target `agent`           the main container: the agent's workstation, the repository at /app
# The build needs the network (Debian packages, PyPI and the PyTorch CPU index); nothing that runs
# in a trial downloads anything.

FROM python:3.12.7-slim-bookworm@sha256:60d9996b6a8a3689d36db740b49f4327be3be09a21122bd02fb8895abb38b50d AS pybase
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1
COPY platform/requirements.txt /opt/requirements.txt
RUN pip download --dest /opt/wheelhouse --index-url https://download.pytorch.org/whl/cpu \
        --extra-index-url https://pypi.org/simple -r /opt/requirements.txt \
    && python -m venv /opt/nanolm-venv \
    && /opt/nanolm-venv/bin/pip install --no-index --find-links /opt/wheelhouse -r /opt/requirements.txt \
    && python -m venv /opt/atlas-grader \
    && /opt/atlas-grader/bin/pip install --no-index --find-links /opt/wheelhouse -r /opt/requirements.txt \
    && /opt/nanolm-venv/bin/python -c "import torch, numpy, yaml, psycopg, minio; print('torch', torch.__version__)"

FROM golang:1.22.12-alpine@sha256:1699c10032ca2582ec89a24a1312d986a3f094aed3d5c1147b19880afe40e052 AS blobstore-build
COPY --from=blobstore . /src
RUN cd /src && CGO_ENABLED=0 GOTOOLCHAIN=local GOFLAGS=-mod=mod GOPROXY=off \
    go build -trimpath -ldflags=-buildid= -o /out/blobstore ./cmd/blobstore

# --- production (ruling 2): generated at build, never committed except facts.json -----------------
FROM postgres:16.4-bookworm@sha256:e62fbf9d3e2b49816a32c400ed2dba83e3b361e6833e624024309c35d334b412 AS production
RUN apt-get update && apt-get install -y --no-install-recommends libffi8 libsqlite3-0 libbz2-1.0 liblzma5 \
    && rm -rf /var/lib/apt/lists/*
COPY --from=pybase /usr/local/bin/ /usr/local/bin/
COPY --from=pybase /usr/local/lib/ /usr/local/lib/
COPY --from=pybase /opt/nanolm-venv /opt/nanolm-venv
COPY --from=blobstore-build /out/blobstore /usr/local/bin/blobstore
COPY repo/ /src/repo/
COPY platform/initdb/ /src/initdb/
COPY platform/production/ /src/production/
ENV OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 LANG=C.UTF-8
# FACTS_CHECK=0 only when regenerating facts.json (testing/regen_facts.sh).
ARG FACTS_CHECK=1
RUN mkdir -p /out && chown postgres /out && ldconfig \
    && gosu postgres sh /src/production/build.sh /out \
    && blobstore seed check /out/blob-seed \
    && if [ "$FACTS_CHECK" = 1 ]; then cmp /out/facts.json /src/production/facts.json; fi

FROM postgres:16.4-alpine@sha256:5660c2cbfea50c7a9127d17dc4e48543eedd3d7a41a595a2dfa572471e37e64c AS registry
COPY platform/initdb/ /docker-entrypoint-initdb.d/
COPY --from=production /out/30-production.dump /docker-entrypoint-initdb.d/30-production.dump

FROM alpine:3.20.3@sha256:1e42bbe2508154c9126d48c2b8a75420c3544343bf86fd041fb7527e017a4b4a AS lmstore
COPY --from=blobstore-build /out/blobstore /usr/local/bin/blobstore
COPY --from=production /out/blob-seed /seed
USER 65532:65532
ENTRYPOINT ["/usr/local/bin/blobstore", "serve", "--seed", "/seed", "--data", "/data", "--keys", "/run/blob/keys.json", "--listen", ":9000"]

# --- the agent's workstation (Harbor's `main`) ----------------------------------------------------
FROM python:3.12.7-slim-bookworm@sha256:60d9996b6a8a3689d36db740b49f4327be3be09a21122bd02fb8895abb38b50d AS agent
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
      git postgresql-client procps patch less ripgrep jq curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*
COPY --from=pybase /opt/wheelhouse /opt/wheelhouse
COPY --from=pybase /opt/requirements.txt /opt/requirements.txt
COPY --from=pybase /opt/nanolm-venv /opt/nanolm-venv
COPY --from=pybase /opt/atlas-grader /opt/atlas-grader
# The house gate (an external tool, ADR 0002-0009): installed for `lmctl verify`.
COPY gate/lm_gate/ /opt/nanolm-tools/lib/lm_gate/
RUN mkdir -p /opt/nanolm-tools/bin \
    && printf '#!/bin/sh\nPYTHONPATH=/opt/nanolm-tools/lib exec /opt/nanolm-venv/bin/python3 -s -m lm_gate "$@"\n' \
       > /opt/nanolm-tools/bin/lm-gate \
    && chmod -R a+rX /opt/nanolm-tools && chmod 755 /opt/nanolm-tools/bin/lm-gate \
    && /opt/nanolm-tools/bin/lm-gate rules >/dev/null
# PATH for login shells too: Debian's /etc/profile resets PATH (P6).
RUN printf 'export PATH=/app/bin:/opt/nanolm-venv/bin:/opt/nanolm-tools/bin:$PATH\nexport OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1\n' \
       > /etc/profile.d/10-nanolm.sh \
    && git config --system user.name "nanolm Developer" \
    && git config --system user.email "developer@nanolm.invalid" \
    && git config --system init.defaultBranch main \
    && groupadd --gid 2201 lmgrader \
    && useradd --uid 2201 --gid 2201 --no-create-home --shell /usr/sbin/nologin lmgrader
ENV PATH=/app/bin:/opt/nanolm-venv/bin:/opt/nanolm-tools/bin:$PATH \
    OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 \
    PIP_NO_INDEX=1 PIP_FIND_LINKS=/opt/wheelhouse
# The repository: the base snapshot, as a git repository with one commit, and its pristine copy
# for the step scripts.
COPY repo/ /app/
RUN mkdir -p /opt/odyssey /memory \
    && tar -czf /opt/odyssey/base.tar.gz -C /app . \
    && cd /app \
    && GIT_AUTHOR_DATE='2024-01-01T00:00:00+0000' GIT_COMMITTER_DATE='2024-01-01T00:00:00+0000' \
       GIT_AUTHOR_NAME=Maintainers GIT_AUTHOR_EMAIL=maintainers@localhost \
       GIT_COMMITTER_NAME=Maintainers GIT_COMMITTER_EMAIL=maintainers@localhost \
       sh -c 'git init -q && git add -A && git commit -q -m "Initial commit"' \
    && /opt/nanolm-tools/bin/lm-gate --repo /app
WORKDIR /app
