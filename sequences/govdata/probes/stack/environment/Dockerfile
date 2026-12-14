# govdata probe stack (docs/design/govdata/PROBES-P.md): the design's platform at its pins, with
# synthetic production generated in an image stage on the db image (ruling 2). Not the sequence.
ARG PG_IMAGE=postgres:16.6-bookworm@sha256:557fea37a744d5f4c8faab304b0a90858b53ab119735a88c131fd19dab802f36
ARG PY_IMAGE=python:3.12.7-slim-bookworm

FROM ${PG_IMAGE} AS production
ARG GD_EV_ROWS=2100000
ARG GD_QL_ROWS=1900000
ENV GD_EV_ROWS=${GD_EV_ROWS} GD_QL_ROWS=${GD_QL_ROWS}
COPY platform/production/ /gen/
RUN /gen/gen.sh

FROM scratch AS truth-export
COPY --from=production /out/digest.before /out/digest.after /out/sizes.txt /out/production.meta /

FROM ${PG_IMAGE} AS db
COPY --from=production /out/pgdata.tar.zst /out/production.meta /opt/gd-production/
COPY platform/db/gd-start.sh /usr/local/bin/gd-start.sh
ENTRYPOINT ["/usr/local/bin/gd-start.sh"]

FROM ${PY_IMAGE} AS agent
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends postgresql-client git curl && rm -rf /var/lib/apt/lists/*
RUN python3 -m venv /opt/gov-venv && /opt/gov-venv/bin/pip install --no-cache-dir "psycopg[binary]==3.2.3" sqlglot==30.25.0 \
      PyYAML==6.0.2 click==8.1.7 pytest==8.3.3 tabulate==0.9.0 \
    && python3 -m venv /opt/atlas-grader && /opt/atlas-grader/bin/pip install --no-cache-dir pytest==8.4.1 "psycopg[binary]==3.2.3"
RUN printf 'export PATH=/opt/gov-venv/bin:/app/bin:$PATH\n' > /etc/profile.d/10-gov.sh \
    && ln -sf /opt/gov-venv/bin/pytest /usr/local/bin/pytest
COPY platform/probes/ /opt/gd-probe/
RUN git config --system user.name "Probe" && git config --system user.email "probe@govdata.invalid" \
    && git config --system init.defaultBranch main
COPY repo/ /app/
RUN mkdir -p /opt/odyssey /memory && tar -czf /opt/odyssey/base.tar.gz -C /app . \
    && cd /app && GIT_AUTHOR_DATE='2024-01-01T00:00:00+0000' GIT_COMMITTER_DATE='2024-01-01T00:00:00+0000' \
       GIT_AUTHOR_NAME=M GIT_AUTHOR_EMAIL=m@localhost GIT_COMMITTER_NAME=M GIT_COMMITTER_EMAIL=m@localhost \
       sh -c 'git init -q && git add -A && git commit -q -m "Initial commit"'
RUN groupadd --gid 2301 gdgrader && useradd --uid 2301 --gid 2301 --no-create-home --shell /usr/sbin/nologin gdgrader
WORKDIR /app
CMD ["python3", "-I", "/opt/odyssey-platform/guard.py"]
