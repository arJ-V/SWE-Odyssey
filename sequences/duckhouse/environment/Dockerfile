# duckhouse images, built by Harbor from this context (see docker-compose.yaml).
#   target `runtime`        Python 3.12.8 with the agent's toolchain in /opt/dh-venv (dbt-core 1.11.17,
#                           dbt-duckdb 1.11.1, duckdb 1.5.5; requirements.lock, pinned by hash; the house
#                           linter `ducklint` from ducklint/), which
#                           bin/dh, bin/ducklint and the agent's own dbt runs use, and the platform's grader
#                           venv /opt/atlas-grader (pytest; it runs the graders' test files)
#   target `platform-data`  the platform's data and the graders' toolchain. Its build installs a
#                           standalone CPython 3.12.8 with the graders' packages (grader/requirements.lock)
#                           into /opt/dh-grader, generates the vendors' drops into /srv/drops with a fixed
#                           seed (platform/seedgen/generate.py) and signs finance's closes into
#                           /srv/finance-close by running the base repository's own logic at each close
#                           (platform/seedgen/close.py), and replays production's schedule into
#                           /srv/warehouse-prod (platform/seedgen/history.py); no manifest and no
#                           generator stay. At start the `platform-data` service copies the four trees
#                           into named volumes that main mounts read-only
#   target `agent`          the main container: the agent's workstation, the repository at /app
# The build needs the network (Debian packages, PyPI, the standalone CPython from GitHub, pinned by
# sha256); nothing that runs in a trial downloads anything: the duckdb 1.5.5 wheel has ICU, JSON and
# Parquet built in, and the project installs no dbt packages (testing/fact_probes).

FROM python:3.12.8-slim-bookworm@sha256:2199a62885a12290dc9c5be3ca0681d367576ab7bf037da120e564723292a2f0 AS runtime

ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends git patch procps \
    && rm -rf /var/lib/apt/lists/*

# The warehouse's toolchain (the agent's): dbt and DuckDB, pinned by hash.
COPY requirements.lock /tmp/requirements.lock
RUN python3 -m venv /opt/dh-venv \
    && /opt/dh-venv/bin/pip install --no-cache-dir --require-hashes -r /tmp/requirements.lock \
    && rm /tmp/requirements.lock
# The platform's grader venv: pytest only; graders build and query with /opt/dh-grader, never with
# this interpreter's packages or with /opt/dh-venv.
RUN python3 -m venv /opt/atlas-grader \
    && /opt/atlas-grader/bin/pip install --no-cache-dir pytest==8.4.1
# The house linter ships with the toolchain, as a package of /opt/dh-venv (bin/ducklint is its launcher).
COPY ducklint/ducklint/ /opt/dh-venv/lib/python3.12/site-packages/ducklint/
RUN /opt/dh-venv/bin/python -c "import ducklint.cli" \
    && printf 'export PATH=/opt/dh-venv/bin:$PATH\n' > /etc/profile.d/10-dh-venv.sh
ENV PATH=/opt/dh-venv/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
    DBT_SEND_ANONYMOUS_USAGE_STATS=false \
    DO_NOT_TRACK=1

# --- the platform's data and the graders' toolchain (service `platform-data`; read-only in main) ----
FROM python:3.12.8-slim-bookworm@sha256:2199a62885a12290dc9c5be3ca0681d367576ab7bf037da120e564723292a2f0 AS platform-data
ARG TARGETARCH
COPY grader/install_python.py /tmp/install_python.py
RUN python3 /tmp/install_python.py "$TARGETARCH" /opt/dh-grader/python && rm /tmp/install_python.py
COPY grader/requirements.lock /tmp/requirements.lock
RUN /opt/dh-grader/python/bin/python3 -m pip install --no-cache-dir --require-hashes -r /tmp/requirements.lock \
    && rm /tmp/requirements.lock \
    && mkdir -p /opt/dh-grader/bin \
    && ln -s ../python/bin/python3 /opt/dh-grader/bin/python \
    && find /opt/dh-grader -name '__pycache__' -prune -exec rm -rf {} + \
    && /opt/dh-grader/bin/python -I -c "import dbt.version, duckdb, pyarrow, pytz, pytest; print(dbt.version.__version__, duckdb.__version__)"
# The graders' floor gate runs the same house linter, from this read-only toolchain.
COPY ducklint/ducklint/ /opt/dh-grader/python/lib/python3.12/site-packages/ducklint/
# The vendors' files (fixed seed): the whole history to the build's scratch (/opt/platform-build/full), and
# the landing as it stands at the end of October to /srv/drops (Siskin's events for its 35-day window).
# Then finance's closes, signed by the base repository's own logic run month by month over the files that
# had arrived by each close date, and finance's code list. Then production's warehouse: the base
# repository's own tool replays production's nightly runs and weekend backfills over the landing as it
# stood each night (platform/seedgen/history.py) into /srv/warehouse-prod. Everything copied into the
# volumes is readable by the agent (root in main), so only the vendors' and finance's files and
# production's warehouse go there: the generator writes no manifest here (the graders' copy is
# testing/fact_probes/seed_manifest.json, never in an image), the drop root must hold the four vendors'
# directories and nothing else, and the generator, the full history and the scratch are deleted. The
# platform probe (DHP-1) checks the same in a trial-identical main.
COPY platform/seedgen/ /opt/seedgen/
RUN /opt/dh-grader/bin/python -I -B /opt/seedgen/generate.py /srv/drops --full /opt/platform-build/full \
    && test "$(ls -A /srv/drops | tr '\n' ' ')" = "plover rookbook siskin tallybird "
COPY repo/ /opt/seedgen/repo/
RUN /opt/dh-grader/bin/python -I -B /opt/seedgen/close.py /opt/seedgen/repo /opt/platform-build/full /srv/finance-close
RUN /opt/dh-grader/bin/python -I -B /opt/seedgen/history.py /opt/seedgen/repo /opt/platform-build/full /srv/drops \
        /srv/finance-close /srv/warehouse-prod/duckhouse.duckdb \
    && test "$(ls -A /srv/drops | tr '\n' ' ')" = "plover rookbook siskin tallybird " \
    && test "$(ls -A /srv/warehouse-prod)" = "duckhouse.duckdb" \
    && rm -rf /opt/seedgen /opt/platform-build \
    && find /opt/dh-grader -name '__pycache__' -prune -exec rm -rf {} + \
    && chmod -R a+rX,go-w /opt/dh-grader /srv/drops /srv/finance-close /srv/warehouse-prod
COPY grader/fill.sh /usr/local/bin/dh-platform-fill
RUN chmod 755 /usr/local/bin/dh-platform-fill
CMD ["/usr/local/bin/dh-platform-fill"]

# --- the agent's workstation (Harbor's `main`) ----------------------------------------------------
FROM runtime AS agent
RUN git config --system user.name "Duckhouse Developer" \
    && git config --system user.email "developer@duckhouse.invalid" \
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
# The graders' account: their builds' warehouses, the floor gate's parse and their DuckDB reads run as
# this account or as `nobody`, never as root. Its uid and gid are [platform].accounts' (sequence.toml):
# graders use that number, not this file. /srv/drops, /srv/finance-close and /opt/dh-grader are the
# read-only volumes of the `platform-data` service (docker-compose.yaml).
RUN mkdir -p /srv/drops /srv/finance-close /srv/warehouse-prod /opt/dh-grader \
    && groupadd --gid 2301 dhgrader \
    && useradd --uid 2301 --gid 2301 --no-create-home --shell /usr/sbin/nologin dhgrader
ENV DH_DROPS_ROOT=/srv/drops \
    DH_CLOSE_ROOT=/srv/finance-close \
    DH_PROD_WAREHOUSE=/srv/warehouse-prod/duckhouse.duckdb
WORKDIR /app
CMD ["python3", "-I", "/opt/odyssey-platform/guard.py"]
