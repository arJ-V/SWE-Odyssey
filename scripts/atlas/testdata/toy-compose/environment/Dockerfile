# toy-compose images, built by Harbor from this context (see docker-compose.yaml).
#   target `agent`   the main container: the agent's workstation, the repository at /app
# The build needs the network (Debian packages, PyPI for the grader venv, Go modules); nothing
# that runs in a trial downloads anything: Go builds read modules only from the warm module cache
# baked in here (GOPROXY=off) and never fetch a toolchain (GOTOOLCHAIN=local).

FROM golang:1.27.3-bookworm@sha256:dc0963f32053e4bc451d24d87e3892d42d01021b61f093e98eb95c0352bb84b0 AS toolchain

ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
      python3 python3-venv postgresql-client \
    && rm -rf /var/lib/apt/lists/*

# Graders' toolchain (pytest, as atlas's, and a Postgres client of their own, psycopg with its own
# libpq: graders never run main's psql), so no test.sh downloads anything at grade time.
RUN python3 -m venv /opt/atlas-grader && /opt/atlas-grader/bin/pip install --no-cache-dir \
      pytest==8.4.1 "psycopg[binary]==3.2.3"
# Browser checks (compose_grader.browser): Python Playwright in the grader venv, its Chromium headless
# shell and the libraries the shell needs; readable by the graders' browser account.
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/ms-playwright
RUN /opt/atlas-grader/bin/pip install --no-cache-dir playwright==1.65.2 \
    && /opt/atlas-grader/bin/playwright install --with-deps --only-shell chromium \
    && chmod -R a+rX /opt/ms-playwright

# Warm module cache: the repository's dependencies, downloaded once at build time. The cache is
# world-readable, so graders can build the agent's tree as `nobody` without the network.
COPY repo/go.mod repo/go.sum /tmp/warm/
RUN cd /tmp/warm && GOFLAGS=-mod=mod go mod download all && rm -rf /tmp/warm
ENV GOPROXY=off GOTOOLCHAIN=local GOFLAGS=-mod=readonly CGO_ENABLED=0

# --- the agent's workstation (Harbor's `main`) ----------------------------------------------------
FROM toolchain AS agent
RUN git config --system user.name "Shelf Developer" \
    && git config --system user.email "developer@shelf.invalid" \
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
# Warm build cache (root's): the base compiled once, so the first deploy is quick.
RUN cd /app && go build -o /tmp/warm-shelf ./cmd/shelf && rm -f /tmp/warm-shelf
# For graders: a warm build cache they copy into their run's HOME before building the agent's tree
# as `nobody` (compose_grader.seed_cache; never written in a trial), and the account their frozen
# receiver runs under, neither `nobody` nor root, so the code under test cannot signal or replace it.
# Its uid and gid are [platform].accounts' (sequence.toml): graders use that number, not this file.
RUN mkdir -p /opt/shelf-grader \
    && cd /app && GOCACHE=/opt/shelf-grader/gocache go build -o /tmp/warm-shelf ./cmd/shelf && rm -f /tmp/warm-shelf \
    && chmod -R a+rX /opt/shelf-grader \
    && groupadd --gid 2001 shelfgrader \
    && useradd --uid 2001 --gid 2001 --no-create-home --shell /usr/sbin/nologin shelfgrader
WORKDIR /app
CMD ["python3", "-I", "/opt/odyssey-platform/guard.py"]
