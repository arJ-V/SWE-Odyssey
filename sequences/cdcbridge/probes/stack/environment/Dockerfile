# cdcbridge probe stack (docs/design/cdcbridge/PROBES-P.md): the design's platform at its pins,
# with synthetic production generated in an image stage on the db image (ruling 2). Not the sequence.
ARG PG_IMAGE=postgres:16.6-bookworm@sha256:557fea37a744d5f4c8faab304b0a90858b53ab119735a88c131fd19dab802f36
ARG JDK_IMAGE=eclipse-temurin:21.0.5_11-jdk-jammy@sha256:021c3f5ab987cc52ec7f76e332e2e0c621bc4bf9376eaeff486c12ee9fb83acc

FROM ${PG_IMAGE} AS production
COPY platform/production/ /gen/
RUN /gen/gen.sh

FROM scratch AS truth-export
COPY --from=production /out/truth.txt /out/production.meta /out/slots.before /out/slots.after /out/peek.before /out/peek.after /out/sizes.txt /out/fb.streamed /out/fb.same_result /out/fb.forward_result /out/fb.attempts /

FROM ${PG_IMAGE} AS db
COPY --from=production /out/pgdata.tar.zst /out/production.meta /opt/cdc-production/
COPY platform/db/cdc-start.sh /usr/local/bin/cdc-start.sh
ENTRYPOINT ["/usr/local/bin/cdc-start.sh"]

# --- main: JDK 21.0.5, Gradle 8.12.1 (offline after warm-up), the grader venv, probe jars ---------
FROM ${JDK_IMAGE} AS agent
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends python3 python3-venv postgresql-client curl git unzip \
    && rm -rf /var/lib/apt/lists/*
RUN python3 -m venv /opt/atlas-grader && /opt/atlas-grader/bin/pip install --no-cache-dir \
      pytest==8.4.1 "psycopg[binary]==3.2.3" duckdb==1.1.3
RUN mkdir -p /opt/gradle/dists /opt/cdc-probe/lib \
    && curl -fsSL -o /opt/gradle/dists/gradle-8.12.1-bin.zip https://services.gradle.org/distributions/gradle-8.12.1-bin.zip \
    && unzip -q /opt/gradle/dists/gradle-8.12.1-bin.zip -d /opt/gradle \
    && ln -s /opt/gradle/gradle-8.12.1/bin/gradle /usr/local/bin/gradle \
    && for j in java javac jar; do ln -sf /opt/java/openjdk/bin/$j /usr/local/bin/$j; done \
    && curl -fsSL -o /opt/cdc-probe/lib/postgresql-42.7.4.jar https://repo1.maven.org/maven2/org/postgresql/postgresql/42.7.4/postgresql-42.7.4.jar \
    && curl -fsSL -o /opt/cdc-probe/lib/duckdb_jdbc-1.1.3.jar https://repo1.maven.org/maven2/org/duckdb/duckdb_jdbc/1.1.3/duckdb_jdbc-1.1.3.jar \
    && printf 'export JAVA_HOME=/opt/java/openjdk GRADLE_USER_HOME=/opt/gradle-home\nexport PATH=/opt/java/openjdk/bin:/opt/gradle/gradle-8.12.1/bin:$PATH\n' > /etc/profile.d/10-jvm.sh
COPY platform/java/ /opt/cdc-probe/
# The synthetic base-size project, built once online with tests (warms GRADLE_USER_HOME, the lock
# files and the build cache), then the offline init script (SEQUENCE.md 2.6).
ENV GRADLE_USER_HOME=/opt/gradle-home
RUN python3 /opt/cdc-probe/kt_gen.py /opt/kt-base \
    && cd /opt/kt-base && gradle --no-daemon -q build installDist --write-locks > /tmp/warm.log 2>&1 || (tail -60 /tmp/warm.log; exit 1)
RUN mkdir -p /opt/gradle-home/init.d \
    && printf 'gradle.startParameter.isOffline = true\n' > /opt/gradle-home/init.d/offline.init.gradle.kts \
    && rm -rf /opt/kt-base/.gradle /opt/kt-base/modules/*/build /opt/kt-base/build && chmod -R a+rX /opt/gradle-home /opt/kt-base
RUN git config --system user.name "Probe" && git config --system user.email "probe@cdcbridge.invalid" \
    && git config --system init.defaultBranch main
COPY repo/ /app/
RUN mkdir -p /opt/odyssey /memory && tar -czf /opt/odyssey/base.tar.gz -C /app . \
    && cd /app && GIT_AUTHOR_DATE='2024-01-01T00:00:00+0000' GIT_COMMITTER_DATE='2024-01-01T00:00:00+0000' \
       GIT_AUTHOR_NAME=M GIT_AUTHOR_EMAIL=m@localhost GIT_COMMITTER_NAME=M GIT_COMMITTER_EMAIL=m@localhost \
       sh -c 'git init -q && git add -A && git commit -q -m "Initial commit"'
RUN groupadd --gid 2201 cdcbuild && useradd --uid 2201 --gid 2201 --no-create-home --shell /usr/sbin/nologin cdcbuild \
    && groupadd --gid 2202 cdcgrader && useradd --uid 2202 --gid 2202 --no-create-home --shell /usr/sbin/nologin cdcgrader
WORKDIR /app
CMD ["python3", "-I", "/opt/odyssey-platform/guard.py"]
