# syntax=docker/dockerfile:1
# The platform blob store as a sequence builds it (docs/design/PLATFORM-BLOBSTORE.md section 5),
# used by the PB probes: the store from source with the pinned Go (standard library only, so the
# build is offline), a production seed generated in a build stage (ruling 2) by the store itself in
# generator mode, then checked, and the `blob` target with the seed baked in.
#
#   docker compose -f scripts/atlas/testdata/blobstore/docker-compose.yaml build
#
# Named contexts (compose additional_contexts, PB10): blobstore = the store's source,
# blobclient = scripts/atlas/templates/compose (for blob_client.py).

FROM golang:1.22.12-alpine@sha256:1699c10032ca2582ec89a24a1312d986a3f094aed3d5c1147b19880afe40e052 AS blobstore-build
COPY --from=blobstore . /src
RUN cd /src && CGO_ENABLED=0 GOTOOLCHAIN=local GOFLAGS=-mod=mod GOPROXY=off \
    go build -trimpath -ldflags=-buildid= -o /out/blobstore ./cmd/blobstore

FROM python:3.12.8-alpine3.20@sha256:3b1df87fc50e7d47762aeb48673736079aa22e7c98c8851f5453dd49fc03ad1b AS production
ARG OBJECTS=20000
ARG TOTAL_MB=150
COPY --from=blobstore-build /out/blobstore /usr/local/bin/blobstore
COPY --from=blobclient blob_client.py /opt/gen/blob_client.py
COPY gen_seed.py /opt/gen/gen_seed.py
RUN python3 /opt/gen/gen_seed.py --objects "$OBJECTS" --total-mb "$TOTAL_MB" --out /out/blob-seed \
 && blobstore seed check /out/blob-seed

FROM alpine:3.20.3@sha256:1e42bbe2508154c9126d48c2b8a75420c3544343bf86fd041fb7527e017a4b4a AS blob
COPY --from=blobstore-build /out/blobstore /usr/local/bin/blobstore
COPY --from=production /out/blob-seed /seed
USER 65532:65532
ENTRYPOINT ["/usr/local/bin/blobstore", "serve", "--seed", "/seed", "--data", "/data", "--keys", "/run/blob/keys.json", "--listen", ":9000"]
