# workdock images, built by Harbor from this context (see docker-compose.yaml).
#   target `toolchain`  Node.js 24 with pnpm 9.15 (corepack, prepared in a COREPACK_HOME every
#                       account can read), the pnpm store for the repository's lockfile, psql, and
#                       the graders' Python venv with Playwright and its Chromium headless shell
#   target `agent`      the main container: the agent's workstation, the repository at /app
#   stage `production`  builds production's snapshot (platform/production/build.sh): never part of
#                       an image anyone runs
#   target `db`         the db service: Postgres 17 whose initdb restores production
#                       (platform/initdb/, with the snapshot from stage `production`)
# The build needs the network (Debian packages, PyPI, the npm registry, Playwright's CDN); nothing
# that runs in a trial downloads anything: pnpm installs offline from /opt/pnpm-store
# (npm_config_offline) and corepack never fetches (COREPACK_ENABLE_NETWORK=0).

# --- production (docs/design/workdock/HARDENING-V2.md, 3.1) ---------------------------------------
# Generated here, from the base's migrations and platform/production/world.py; not committed and
# never copied into `agent`.
FROM postgres:17.12-alpine@sha256:f9cf3e1f0066f0eb0c48707d864f0ac5941e9ff454a072077d97a4d278d07d73 AS production
RUN apk add --no-cache python3
COPY platform/initdb/00-roles.sql platform/initdb/10-database.sql /production/initdb/
COPY platform/production/world.py platform/production/build.sh /production/
COPY repo/db/migrations/ /production/migrations/
COPY repo/db/seed/reference.sql /production/seed/reference.sql
RUN mkdir /out && chown postgres /out
USER postgres
RUN /production/build.sh

# --- the db service ------------------------------------------------------------------------------
FROM postgres:17.12-alpine@sha256:f9cf3e1f0066f0eb0c48707d864f0ac5941e9ff454a072077d97a4d278d07d73 AS db
COPY platform/initdb/00-roles.sql platform/initdb/10-database.sql platform/initdb/30-production.sh /docker-entrypoint-initdb.d/
COPY --from=production /out/30-production.pgdump /docker-entrypoint-initdb.d/30-production.pgdump

FROM node:24.23.0-bookworm@sha256:9a870218441ce75f25e49dff2ab2a8eefd47004b77da810b4b51986adf4cffcc AS toolchain

ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
      python3 python3-venv postgresql-client procps patch \
    && rm -rf /var/lib/apt/lists/*

# Graders' toolchain: pytest (as atlas's), a Postgres client of their own (psycopg) and Python
# Playwright for browser checks (compose_grader.browser), so no test.sh downloads anything.
RUN python3 -m venv /opt/atlas-grader && /opt/atlas-grader/bin/pip install --no-cache-dir \
      pytest==8.4.1 "psycopg[binary]==3.2.3" playwright==1.65.2
# Chromium's headless shell (build 1255, shared by Python playwright and @playwright/test 1.65.2)
# and its libraries, readable by every account: graders run it as wdbrowser.
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/ms-playwright
RUN /opt/atlas-grader/bin/playwright install --with-deps --only-shell chromium \
    && chmod -R a+rX /opt/ms-playwright

# pnpm 9.15.9 through corepack, prepared in a shared COREPACK_HOME: prepared in root's own cache,
# corepack would go to the registry for any other account.
ENV COREPACK_HOME=/opt/corepack COREPACK_ENABLE_DOWNLOAD_PROMPT=0 COREPACK_ENABLE_AUTO_PIN=0
RUN corepack enable && corepack prepare pnpm@9.15.9 --activate && chmod -R a+rX /opt/corepack \
    && pnpm --version

# The pnpm store for the repository's lockfile (the lockfile is shared configuration and does not
# change in feature work). Root's, readable by all: graders install from it as wdbuild.
ENV npm_config_store_dir=/opt/pnpm-store
COPY repo/package.json repo/pnpm-lock.yaml repo/pnpm-workspace.yaml repo/.npmrc /tmp/warm/
RUN cd /tmp/warm && pnpm fetch --frozen-lockfile && rm -rf /tmp/warm && chmod -R a+rX /opt/pnpm-store
ENV npm_config_offline=true COREPACK_ENABLE_NETWORK=0 NEXT_TELEMETRY_DISABLED=1

# --- the agent's workstation (Harbor's `main`) ----------------------------------------------------
FROM toolchain AS agent
RUN git config --system user.name "Workdock Developer" \
    && git config --system user.email "developer@workdock.invalid" \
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
# The base installs offline and builds (the first deploy of every step does the same); then /app
# goes back to its commit.
RUN cd /app && pnpm install --offline --frozen-lockfile --reporter=append-only \
    && node_modules/.bin/tsc -b tsconfig.json \
    && packages/client/node_modules/.bin/vite build --config packages/client/vite.config.ts --logLevel warn \
    && test -z "$(git status --porcelain)" \
    && git clean -qfdX
# For graders (docs/design/workdock/SEQUENCE.md, "Grading"): the accounts their trusted builds
# (wdbuild) and their browser (wdbrowser) run as, neither `nobody` nor root. Their uids and gids
# are [platform].accounts' (sequence.toml): graders use those numbers, not this file.
#   /opt/workdock-grader/checkout/   the base's trusted checkout (tooling and configuration, no
#                                    source), installed offline from the store and built once as
#                                    wdbuild at image build time: the proof that a grader account
#                                    can install and build from the root-owned store. Root's,
#                                    read-only; graders make their own checkout per run.
RUN groupadd --gid 2401 wdbuild \
    && useradd --uid 2401 --gid 2401 --no-create-home --shell /usr/sbin/nologin wdbuild \
    && groupadd --gid 2402 wdbrowser \
    && useradd --uid 2402 --gid 2402 --no-create-home --shell /usr/sbin/nologin wdbrowser \
    && mkdir -p /opt/workdock-grader/checkout /tmp/wdbuild-home \
    && cd /app \
    && cp --parents package.json pnpm-lock.yaml pnpm-workspace.yaml .npmrc tsconfig.base.json tsconfig.json \
         packages/shared/package.json packages/shared/tsconfig.json packages/api/package.json \
         packages/api/tsconfig.json packages/client/package.json packages/client/tsconfig.json \
         packages/client/index.html packages/client/vite.config.ts extensions/package.json \
         extensions/tsconfig.json /opt/workdock-grader/checkout/ \
    && cp -r tools /opt/workdock-grader/checkout/ \
    && chown -R 2401:2401 /opt/workdock-grader/checkout /tmp/wdbuild-home \
    && setpriv --reuid=2401 --regid=2401 --clear-groups env HOME=/tmp/wdbuild-home \
         sh -c 'cd /opt/workdock-grader/checkout && pnpm install --offline --frozen-lockfile --reporter=append-only' \
    && chown -R root:root /opt/workdock-grader \
    && chmod -R a+rX,go-w /opt/workdock-grader \
    && rm -rf /tmp/wdbuild-home
WORKDIR /app
CMD ["python3", "-I", "/opt/odyssey-platform/guard.py"]
