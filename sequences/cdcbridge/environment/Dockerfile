# cdcbridge images (SEQUENCE.md 2.1-2.7). Targets:
#   production     the generator: initdb, the shop's history driven through the BASE release's own
#                  cdcctl, the drill, the backlog; PGDATA tarball + warehouse + LSN-free truth (2.5)
#   truth-export   the truth and production.lock only, for committing (sequences/cdcbridge/production-truth)
#   db             postgres 16.6 restoring that PGDATA onto tmpfs at every start
#   platform-data  fills read-only volumes: the production warehouse and the graders' toolchain
#   agent          main: JDK 21, Gradle 8.12.1 offline with warm caches, the repository at /app
# The production and db stages are FROM the same PG_IMAGE digest (ruling 2); a PGDATA never
# crosses an architecture or a build. Nothing from `production` reaches `agent`.
ARG PG_IMAGE=postgres:16.6-bookworm@sha256:557fea37a744d5f4c8faab304b0a90858b53ab119735a88c131fd19dab802f36
ARG JDK_IMAGE=eclipse-temurin:21.0.5_11-jdk-jammy@sha256:021c3f5ab987cc52ec7f76e332e2e0c621bc4bf9376eaeff486c12ee9fb83acc

# --- the JVM toolchain ------------------------------------------------------------------------------
FROM ${JDK_IMAGE} AS jvm
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends python3 python3-venv postgresql-client git curl unzip zstd \
    && rm -rf /var/lib/apt/lists/*
RUN mkdir -p /opt/gradle/dists \
    && curl -fsSL -o /opt/gradle/dists/gradle-8.12.1-bin.zip https://services.gradle.org/distributions/gradle-8.12.1-bin.zip \
    && echo "8d97a97984f6cbd2b85fe4c60a743440a347544bf18818048e611f5288d46c94  /opt/gradle/dists/gradle-8.12.1-bin.zip" | sha256sum -c - \
    && unzip -q /opt/gradle/dists/gradle-8.12.1-bin.zip -d /opt/gradle \
    && ln -s /opt/gradle/gradle-8.12.1/bin/gradle /usr/local/bin/gradle \
    && for j in java javac jar; do ln -sf /opt/java/openjdk/bin/$j /usr/local/bin/$j; done \
    && printf 'export JAVA_HOME=/opt/java/openjdk\nexport GRADLE_USER_HOME=/opt/gradle-home\nexport PATH=/opt/java/openjdk/bin:/opt/gradle/gradle-8.12.1/bin:$PATH\n' > /etc/profile.d/10-jvm.sh
ENV GRADLE_USER_HOME=/opt/gradle-home

# --- warm Gradle: every dependency of the lock, the base tree's build cache, offline afterwards --------
FROM jvm AS warm
# Only what the build reads, so documentation changes do not rebuild production.
COPY repo/settings.gradle.kts repo/build.gradle.kts repo/gradle.properties /opt/warm/
COPY repo/gradle/ /opt/warm/gradle/
COPY repo/modules/ /opt/warm/modules/
COPY repo/tables.yaml /opt/warm/tables.yaml
COPY repo/warehouse/ /opt/warm/warehouse/
RUN cd /opt/warm && gradle --no-daemon -q build :cli:installDist > /tmp/warm.log 2>&1 || (tail -80 /tmp/warm.log; exit 1)
RUN mkdir -p /opt/gradle-home/init.d \
    && printf 'gradle.startParameter.isOffline = true\n' > /opt/gradle-home/init.d/offline.init.gradle.kts \
    && rm -rf /opt/gradle-home/daemon /opt/gradle-home/.tmp /opt/gradle-home/caches/*/fileHashes /opt/gradle-home/caches/journal-1/*.lock \
    && find /opt/gradle-home -name '*.lock' -delete \
    && chmod -R a+rX /opt/gradle-home

# --- the base release's cdcctl for the generator ----------------------------------------------------
# Built from the base's code only (no tests, no marts/exports/dq resources the generator never uses),
# so a change elsewhere in the tree does not regenerate production. Online, its own Gradle home.
FROM ${JDK_IMAGE} AS gen-src
# platform/production/gen-base is the base release's code as production was generated from it
# (tests and the resources the generator never uses left out). Refresh it from repo/ whenever the
# base's bridge changes: production is regenerated and must reproduce the committed truth.
COPY platform/production/gen-base/ /src/

FROM jvm AS gen-build
COPY --from=gen-src /src/ /opt/genbuild/
RUN cd /opt/genbuild && GRADLE_USER_HOME=/tmp/gen-gh gradle --no-daemon -q :cli:installDist > /tmp/gen.log 2>&1 \
    || (tail -60 /tmp/gen.log; exit 1)

# --- the external gate --------------------------------------------------------------------------------
FROM jvm AS gate
COPY platform/gate/ /src/gate/
RUN mkdir -p /out/classes && javac -d /out/classes $(find /src/gate -name '*.java') \
    && printf 'Main-Class: com.fernbrook.gate.Gate\n' > /tmp/manifest \
    && jar cfm /out/cdc-gate.jar /tmp/manifest -C /out/classes .

# --- production (behind the wall) ------------------------------------------------------------------
FROM ${PG_IMAGE} AS production
RUN apt-get update && apt-get install -y --no-install-recommends python3 python3-venv zstd \
    && rm -rf /var/lib/apt/lists/* \
    && python3 -m venv /opt/genv && /opt/genv/bin/pip install --no-cache-dir "psycopg[binary]==3.2.3" duckdb==1.1.3
COPY --from=jvm /opt/java/openjdk /opt/java/openjdk
COPY --from=gen-build /opt/genbuild/modules/cli/build/install/cdcctl /opt/base-cdcctl
COPY repo/tables.yaml /opt/base-repo/tables.yaml
COPY repo/deploy/ /opt/base-repo/deploy/
COPY repo/warehouse/ /opt/base-repo/warehouse/
# Two phases, two layers: the history (2024-03 .. 2026-11-20, most of the time) is cached while the
# late phase (the shop's change, the drill, the last morning, the snapshot and its checks) is worked on.
COPY platform/production/history/ /gen/
RUN mkdir -p /gen/driver /gen-state && /opt/java/openjdk/bin/javac -cp "/opt/base-cdcctl/lib/*" -d /gen/driver /gen/GenDriver.java \
    && /opt/genv/bin/python -u /gen/build.py history
COPY platform/production/late/ /gen/late/
RUN /opt/genv/bin/python -u /gen/build.py late

FROM scratch AS truth-export
COPY --from=production /out/truth/ /truth/
COPY --from=production /out/production.lock /out/slots.json /

# --- db: production restored onto tmpfs at every start ------------------------------------------------
FROM ${PG_IMAGE} AS db
RUN apt-get update && apt-get install -y --no-install-recommends zstd && rm -rf /var/lib/apt/lists/*
COPY --from=production /out/pgdata.tar.zst /out/production.meta /opt/cdc-production/
COPY platform/db/cdc-start.sh /usr/local/bin/cdc-start.sh
ENTRYPOINT ["/usr/local/bin/cdc-start.sh"]

# --- platform-data: read-only volumes for main (never reset) -----------------------------------------
FROM ${PG_IMAGE} AS platform-data
COPY --from=production /out/warehouse.duckdb /out/SHA256SUMS /srv/cdc-production/
COPY --from=jvm /opt/java/openjdk /opt/cdc-grader/jdk
COPY --from=jvm /opt/gradle/gradle-8.12.1 /opt/cdc-grader/gradle
COPY --from=warm /opt/gradle-home /opt/cdc-grader/gradle-home
COPY --from=gate /out/cdc-gate.jar /opt/cdc-grader/cdc-gate.jar
COPY platform/grader/fill.sh /usr/local/bin/cdc-platform-fill
RUN chmod 755 /usr/local/bin/cdc-platform-fill && chmod -R a+rX,go-w /srv/cdc-production /opt/cdc-grader \
    && chmod 444 /srv/cdc-production/warehouse.duckdb
ENTRYPOINT []
CMD ["/usr/local/bin/cdc-platform-fill"]

# --- main: the agent's workstation ---------------------------------------------------------------------
FROM jvm AS agent
RUN python3 -m venv /opt/atlas-grader && /opt/atlas-grader/bin/pip install --no-cache-dir \
      pytest==8.4.1 "psycopg[binary]==3.2.3" duckdb==1.1.3 pytz==2024.2
COPY --from=warm /opt/gradle-home /opt/gradle-home
COPY --from=gate /out/cdc-gate.jar /opt/cdc-tools/cdc-gate.jar
RUN printf '#!/bin/sh\nexec /app/bin/cdcctl "$@"\n' > /usr/local/bin/cdcctl && chmod 755 /usr/local/bin/cdcctl \
    && printf '#!/bin/sh\nexec java -jar /opt/cdc-tools/cdc-gate.jar "$@"\n' > /usr/local/bin/cdc-gate && chmod 755 /usr/local/bin/cdc-gate
RUN git config --system user.name "Fernbrook Data" \
    && git config --system user.email "data-platform@fernbrook.invalid" \
    && git config --system init.defaultBranch main
COPY repo/ /app/
RUN mkdir -p /opt/odyssey /memory \
    && tar -czf /opt/odyssey/base.tar.gz -C /app . \
    && cd /app \
    && GIT_AUTHOR_DATE='2024-01-01T00:00:00+0000' GIT_COMMITTER_DATE='2024-01-01T00:00:00+0000' \
       GIT_AUTHOR_NAME=Maintainers GIT_AUTHOR_EMAIL=maintainers@localhost \
       GIT_COMMITTER_NAME=Maintainers GIT_COMMITTER_EMAIL=maintainers@localhost \
       sh -c 'git init -q && git add -A && git commit -q -m "Initial commit"'
RUN groupadd --gid 2201 cdcbuild && useradd --uid 2201 --gid 2201 --no-create-home --shell /usr/sbin/nologin cdcbuild \
    && groupadd --gid 2202 cdcgrader && useradd --uid 2202 --gid 2202 --no-create-home --shell /usr/sbin/nologin cdcgrader
ENV JAVA_HOME=/opt/java/openjdk GRADLE_USER_HOME=/opt/gradle-home CDC_IDENTITY_FILE=/shared/agent/credentials.env \
    CDC_PRODUCTION_WAREHOUSE=/srv/cdc-production/warehouse.duckdb
WORKDIR /app
CMD ["python3", "-I", "/opt/odyssey-platform/guard.py"]
