# Client images for the PB probes and the client-compatibility runs (built with network access;
# run on the store's internal network). Go: minio-go v7.0.80 and aws-sdk-go-v2 (go.mod, go.sum).
# Python: minio 7.2.10, boto3 1.35.99 (botocore < 1.36) and boto3 1.44.19 (current), each in its
# own virtual environment.
FROM golang:1.24.11-alpine3.22@sha256:fb828ef85a4c4140fae45f145a84ca9c0a83fd0baa437a301b35b551e91ceed5 AS gobuild
WORKDIR /src
COPY go/go.mod go/go.sum ./
RUN go mod download
COPY go/ ./
RUN CGO_ENABLED=0 go build -trimpath -o /out/ ./miniogo ./awsv2 ./loadgen

FROM python:3.12.8-slim-bookworm@sha256:2199a62885a12290dc9c5be3ca0681d367576ab7bf037da120e564723292a2f0
RUN python3 -m venv /opt/minio && /opt/minio/bin/pip install -q minio==7.2.10 \
 && python3 -m venv /opt/boto-1.35 && /opt/boto-1.35/bin/pip install -q boto3==1.35.99 botocore==1.35.99 \
 && python3 -m venv /opt/boto-1.44 && /opt/boto-1.44/bin/pip install -q boto3==1.44.19 botocore==1.44.19 \
 && for v in minio boto-1.35 boto-1.44; do /opt/$v/bin/pip freeze > /opt/$v/freeze.txt; done
COPY --from=gobuild /out/ /usr/local/bin/
COPY python/ /opt/conformance/
WORKDIR /opt/conformance
