# pgshift images, built by Harbor from this context (see docker-compose.yaml). Every version comes from
# SEQUENCE.md "Pinned versions": images by digest, Debian packages by version, gems by repo/Gemfile.lock
# (with its CHECKSUMS, verified by Bundler at install), Python packages by version.
#   target `runtime`      Ruby 3.4.12 with the app's gems in /usr/local/bundle, PGDG's psql 17.12 (for
#                         the agent), git, and the platform's grader venv /opt/atlas-grader (pytest,
#                         psycopg with its own libpq: graders never run main's psql)
#   target `grader-tool`  the graders' toolchain, which the `grader-tool` service copies into two named
#                         volumes that main mounts read-only: /opt/pgshift-grader (Ruby's own Prism for
#                         the trusted shiftctl, a warm bootsnap cache) and /opt/pgshift-prev (the
#                         previous version's frozen gems for the start lockfile), each with a manifest
#   target `production`   a scratch Postgres that builds production's snapshot (platform/production)
#   target `db`           the primary's image: Postgres 17.12 and the snapshot its initdb restores
#   target `agent`        the main container: the agent's workstation, the repository at /app
# The build needs the network (Debian, PGDG, rubygems.org, PyPI); nothing that runs in a trial
# downloads anything.

FROM ruby:3.4.12-slim-bookworm@sha256:c81ac5a2118161a9e01cfbb2da6d68ae1c96d3e6dff14fb1f7f485fee538babe AS runtime

ENV DEBIAN_FRONTEND=noninteractive LANG=C.UTF-8
RUN apt-get update \
 && apt-get install -y --no-install-recommends build-essential libyaml-dev git patch procps less curl \
      ca-certificates gnupg python3 python3-venv tzdata \
 && install -d /usr/share/postgresql-common/pgdg \
 && curl -fsSL -o /usr/share/postgresql-common/pgdg/apt.postgresql.org.asc https://www.postgresql.org/media/keys/ACCC4CF8.asc \
 && echo "deb [signed-by=/usr/share/postgresql-common/pgdg/apt.postgresql.org.asc] https://apt.postgresql.org/pub/repos/apt bookworm-pgdg main" \
      > /etc/apt/sources.list.d/pgdg.list \
 && apt-get update \
 && apt-get install -y --no-install-recommends postgresql-client-17=17.12-1.pgdg12+1 \
 && rm -rf /var/lib/apt/lists/*

# Graders' toolchain: pytest, their own Postgres client (psycopg with its own libpq) and a YAML reader.
RUN python3 -m venv /opt/atlas-grader \
 && /opt/atlas-grader/bin/pip install --no-cache-dir pytest==8.4.1 "psycopg[binary]==3.2.13" PyYAML==6.0.2

# The app's gems, exactly as the lockfile says (BUNDLE_FROZEN; Bundler checks each gem's sha256).
COPY repo/Gemfile repo/Gemfile.lock repo/.ruby-version /tmp/gems/
RUN cd /tmp/gems && BUNDLE_FROZEN=true bundle install --jobs 8 --retry 3 \
 && rm -rf /tmp/gems /usr/local/bundle/cache /root/.bundle /root/.local/share/gem

# --- production (the `db` service's snapshot; never in main) ---------------------------------------
# A scratch Postgres 17.12 (PGDG, the same release as the db image) on which the base's migrations run with
# the base's own runner, production's history is generated and production's hand-made changes applied
# (platform/production/build.sh); the dumps go to the db image. Ruling 2 of the portfolio review: generated
# in an image build stage, never committed.
FROM runtime AS production
RUN apt-get update \
 && apt-get install -y -o Acquire::Retries=5 --no-install-recommends postgresql-17=17.12-1.pgdg12+1 \
 && rm -rf /var/lib/apt/lists/*
COPY repo/ /build/app/
COPY platform/initdb/00-roles.sql platform/initdb/10-database.sql /build/initdb/
COPY platform/production/ /build/production/
RUN sh /build/production/build.sh /build/app /build/initdb /out

# --- db: Postgres 17.12 with the snapshot its initdb restores (platform/initdb/30-production.sh) ---------
FROM postgres:17.12-alpine@sha256:f9cf3e1f0066f0eb0c48707d864f0ac5941e9ff454a072077d97a4d278d07d73 AS db
COPY --from=production /out/ /opt/crateline-production/
RUN chmod -R a+rX /opt/crateline-production

# --- the graders' toolchain (service `grader-tool`; read-only in main) ---------------------------
FROM runtime AS grader-tool
# The previous version's gems: the start lockfile installed on their own, in Bundler's path layout
# (BUNDLE_PATH=/opt/pgshift-prev/bundle), so a previous version booted with that path alone never reads
# main's /usr/local/bundle, which the agent can change. No reference changes Gemfile.lock.
COPY repo/Gemfile repo/Gemfile.lock repo/.ruby-version /tmp/prev/
RUN cd /tmp/prev && mkdir -p /tmp/prev-config \
 && BUNDLE_APP_CONFIG=/tmp/prev-config BUNDLE_PATH=/opt/pgshift-prev/bundle BUNDLE_FROZEN=true \
      bundle install --jobs 8 --retry 3 \
 && rm -rf /opt/pgshift-prev/bundle/ruby/3.4.0/cache /tmp/prev-config \
 && find /opt/pgshift-prev/bundle \( -name gem_make.out -o -name mkmf.log \) -delete \
 && cp /tmp/prev/Gemfile.lock /opt/pgshift-prev/Gemfile.lock \
 && rm -rf /tmp/prev
# Ruby 3.4.12's own Prism (1.5.3; its extension is linked into libruby), for the trusted shiftctl, which
# runs `ruby --disable-gems -I /opt/pgshift-grader/vendor/prism/lib`.
RUN mkdir -p /opt/pgshift-grader/vendor/prism/lib \
 && cp -a /usr/local/lib/ruby/3.4.0/prism.rb /usr/local/lib/ruby/3.4.0/prism /opt/pgshift-grader/vendor/prism/lib/
# A warm bootsnap cache of the gems in /usr/local/bundle, for code under test that graders boot as
# `nobody` (compose_grader.seed_cache copies it into the run's HOME).
COPY repo/Gemfile repo/Gemfile.lock repo/.ruby-version /tmp/warm/
RUN cd /tmp/warm && bundle exec bootsnap precompile --gemfile --cache-dir /opt/pgshift-grader/bootsnap \
 && rm -rf /tmp/warm
COPY grader/fill.sh /usr/local/bin/pgshift-grader-fill
RUN for d in /opt/pgshift-prev /opt/pgshift-grader; do \
      (cd "$d" && find . -type f ! -name MANIFEST.sha256 ! -path './bootsnap/*' -print0 | LC_ALL=C sort -z \
         | xargs -0 sha256sum > "$d/MANIFEST.sha256"); \
    done \
 && chmod -R a+rX /opt/pgshift-prev /opt/pgshift-grader \
 && chmod 755 /usr/local/bin/pgshift-grader-fill
CMD ["/usr/local/bin/pgshift-grader-fill"]

# --- the agent's workstation (Harbor's `main`) ----------------------------------------------------
FROM runtime AS agent
RUN git config --system user.name "Crateline Developer" \
 && git config --system user.email "developer@crateline.invalid" \
 && git config --system init.defaultBranch main
# The repository: the base snapshot, as a git repository with one commit, and its pristine copy for
# the step scripts (docs/SPEC.md section 3, image contract).
COPY repo/ /app/
RUN mkdir -p /opt/odyssey /memory \
 && tar -czf /opt/odyssey/base.tar.gz -C /app . \
 && cd /app \
 && GIT_AUTHOR_DATE='2024-01-01T00:00:00+0000' GIT_COMMITTER_DATE='2024-01-01T00:00:00+0000' \
    GIT_AUTHOR_NAME=Maintainers GIT_AUTHOR_EMAIL=maintainers@localhost \
    GIT_COMMITTER_NAME=Maintainers GIT_COMMITTER_EMAIL=maintainers@localhost \
    sh -c 'git init -q && git add -A && git commit -q -m "Initial commit"'
# The graders' accounts. Their uids and gids are [platform].accounts' (sequence.toml): graders use
# those numbers, not this file. shiftgrader runs the start tree's shiftctl (lint, verify, plan);
# shiftprev runs the previous version (the start tree's web and worker) during a graded release.
# /opt/pgshift-grader and /opt/pgshift-prev are the read-only volumes of the `grader-tool` service.
RUN mkdir -p /opt/pgshift-grader /opt/pgshift-prev \
 && groupadd --gid 2301 shiftgrader \
 && useradd --uid 2301 --gid 2301 --no-create-home --shell /usr/sbin/nologin shiftgrader \
 && groupadd --gid 2302 shiftprev \
 && useradd --uid 2302 --gid 2302 --no-create-home --shell /usr/sbin/nologin shiftprev
WORKDIR /app
CMD ["python3", "-I", "/opt/odyssey-platform/guard.py"]
