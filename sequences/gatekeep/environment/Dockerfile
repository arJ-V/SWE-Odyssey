# gatekeep images, built by Harbor from this context (see docker-compose.yaml).
#   target `toolchain`    Rust 1.88.0 (rustup, the musl target), Python 3.11, Node 20 and TypeScript 5.6,
#                         git, psql, curl
#   target `vendor`       `cargo vendor --locked` of the gateway workspace's and gatectl's locks
#                         (the only stage that downloads crates; every checksum is the lock's)
#   target `tools`        the released gatectl (static musl; version in tools/gatectl.version), gk-upstream
#                         (the graders' frozen copy of the base's gk-devupstream), and the base's gk-meter
#                         and gk-audit-export, frozen for the graders
#   target `production`   production's contents, generated from the base repository's migrations and
#                         bundles by platform/production/build.py (never committed; the raw credentials
#                         it also writes stay in this stage)
#   target `db`           Postgres 17.12 with platform/initdb/ and production: every initdb (every
#                         reset) restores production into the template gatekeep_production and
#                         makes `gatekeep` a copy of it
#   target `grader-tool`  the graders' toolchain, which the `grader-tool` service copies into the
#                         named volume `gk-grader` that main mounts read-only at /opt/gk-grader
#                         (docs/design/gatekeep/SEQUENCE.md, "Grading model"): the toolchain as plain
#                         files, the vendored set, a root-owned CARGO_HOME naming only it, the seeded
#                         musl target `target-sut`, gatectl, c6check, gk-upstream, and a MANIFEST
#   target `agent`        the main container: the agent's workstation, the repository at /app
# The build needs the network (Debian packages, crates.io for the vendor stage, PyPI); nothing that
# runs in a trial downloads anything: every Cargo build is offline from a vendored directory.

FROM rust:1.88.0-slim-bookworm@sha256:38bc5a86d998772d4aec2348656ed21438d20fcdce2795b56ca434cf21430d89 AS toolchain
ENV DEBIAN_FRONTEND=noninteractive
RUN rustup target add x86_64-unknown-linux-musl \
    && apt-get update && apt-get install -y --no-install-recommends \
         python3 python3-venv git patch procps postgresql-client curl ca-certificates file \
    && rm -rf /var/lib/apt/lists/* \
    && rustc -vV | grep -qx 'release: 1.88.0'
# Node 20 and TypeScript 5.6 for the partner SDK (sdk/ts) and its tests; the graders' copy is
# /opt/gk-grader/node (grader-tool stage).
RUN curl -fsSLo /tmp/node.tar.gz https://nodejs.org/dist/v20.18.1/node-v20.18.1-linux-x64.tar.gz \
    && echo "259e5a8bf2e15ecece65bd2a47153262eda71c0b2c9700d5e703ce4951572784  /tmp/node.tar.gz" | sha256sum -c - \
    && mkdir -p /opt/node && tar -xzf /tmp/node.tar.gz -C /opt/node --strip-components=1 && rm /tmp/node.tar.gz \
    && PATH=/opt/node/bin:$PATH npm install -g --no-audit --no-fund --prefix /opt/node typescript@5.6.3 > /dev/null \
    && ln -sf /opt/node/bin/node /opt/node/bin/npm /opt/node/bin/tsc /usr/local/bin/ \
    && node --version | grep -qx v20.18.1 && tsc --version | grep -qx 'Version 5.6.3'

# --- vendored sources -----------------------------------------------------------------------------
FROM toolchain AS vendor
COPY repo/Cargo.toml repo/Cargo.lock /src/ws/
COPY repo/crates/gk-core/Cargo.toml /src/ws/crates/gk-core/
COPY repo/crates/gk-auth/Cargo.toml /src/ws/crates/gk-auth/
COPY repo/crates/gk-policy/Cargo.toml /src/ws/crates/gk-policy/
COPY repo/crates/gk-limits/Cargo.toml /src/ws/crates/gk-limits/
COPY repo/crates/gk-gateway/Cargo.toml /src/ws/crates/gk-gateway/
COPY repo/crates/gk-devupstream/Cargo.toml /src/ws/crates/gk-devupstream/
COPY repo/crates/gk-console/Cargo.toml /src/ws/crates/gk-console/
COPY repo/crates/gk-meter/Cargo.toml /src/ws/crates/gk-meter/
COPY repo/crates/gk-audit-export/Cargo.toml /src/ws/crates/gk-audit-export/
COPY platform/gatectl/Cargo.toml platform/gatectl/Cargo.lock /src/gatectl/
RUN cd /src/ws \
    && for c in gk-core gk-auth gk-policy gk-limits; do mkdir -p crates/$c/src && touch crates/$c/src/lib.rs; done \
    && for c in gk-gateway gk-devupstream; do mkdir -p crates/$c/src && echo 'fn main() {}' > crates/$c/src/main.rs; done \
    && for c in gk-console gk-meter gk-audit-export; do mkdir -p crates/$c/src && echo 'fn main() {}' > crates/$c/src/main.rs && touch crates/$c/src/lib.rs; done \
    && CARGO_HOME=/tmp/ch cargo vendor --locked --versioned-dirs /vendor/ws > /dev/null \
    && cd /src/gatectl && mkdir -p src && echo 'fn main() {}' > src/main.rs \
    && CARGO_HOME=/tmp/ch cargo vendor --locked --versioned-dirs /vendor/tool > /dev/null \
    && chmod -R a+rX,go-w /vendor && rm -rf /tmp/ch

# --- the released tool and the frozen upstreams ---------------------------------------------------
FROM toolchain AS tools
ENV CARGO_BUILD_TARGET=x86_64-unknown-linux-musl \
    CARGO_TARGET_X86_64_UNKNOWN_LINUX_MUSL_LINKER=/usr/local/rustup/toolchains/1.88.0-x86_64-unknown-linux-gnu/lib/rustlib/x86_64-unknown-linux-gnu/bin/rust-lld \
    CARGO_TARGET_X86_64_UNKNOWN_LINUX_MUSL_RUSTFLAGS="-Clinker-flavor=ld.lld -Clink-self-contained=yes" \
    RUSTUP_TOOLCHAIN=1.88.0
COPY --from=vendor /vendor /vendor
COPY platform/gatectl /src/gatectl
COPY repo /src/ws
RUN mkdir -p /out \
    && cd /src/gatectl && rm -rf target \
    && CARGO_HOME=/tmp/ch-tool sh -c 'printf "[source.crates-io]\nreplace-with = \"v\"\n[source.v]\ndirectory = \"/vendor/tool\"\n" > /tmp/ch-tool.toml && mkdir -p /tmp/ch-tool && mv /tmp/ch-tool.toml /tmp/ch-tool/config.toml && cargo build --release --locked --offline' \
    && install -m 0755 target/x86_64-unknown-linux-musl/release/gatectl /out/gatectl \
    && /out/gatectl --version | grep -qx "gatectl $(cat /src/ws/tools/gatectl.version)" \
    && cd /src/ws && rm -rf target .gatekeep \
    && CARGO_HOME=/tmp/ch-ws sh -c 'mkdir -p /tmp/ch-ws && printf "[source.crates-io]\nreplace-with = \"v\"\n[source.v]\ndirectory = \"/vendor/ws\"\n" > /tmp/ch-ws/config.toml && cargo build --release --locked --offline -p gk-devupstream' \
    && install -m 0755 target/x86_64-unknown-linux-musl/release/gk-devupstream /out/gk-upstream \
    && CARGO_HOME=/tmp/ch-ws cargo build --release --locked --offline -p gk-meter -p gk-audit-export \
    && install -m 0755 target/x86_64-unknown-linux-musl/release/gk-meter /out/gk-meter \
    && install -m 0755 target/x86_64-unknown-linux-musl/release/gk-audit-export /out/gk-audit-export \
    && file /out/gatectl /out/gk-upstream | grep -c 'static' | grep -qx 2 \
    && rm -rf /tmp/ch-tool /tmp/ch-ws /src/gatectl/target /src/ws/target

# --- production (service `db`) ----------------------------------------------------------------------
FROM toolchain AS production
COPY platform/production/ /src/production/
COPY repo/db/ /src/repo/db/
COPY repo/policies/ /src/repo/policies/
RUN python3 -I /src/production/build.py --repo /src/repo --out /out \
    && rm /out/facts.json && chmod 0644 /out/production.sql.gz

FROM postgres:17.12-alpine@sha256:f9cf3e1f0066f0eb0c48707d864f0ac5941e9ff454a072077d97a4d278d07d73 AS db
COPY --chmod=0755 platform/initdb/ /docker-entrypoint-initdb.d/
COPY --from=production /out/production.sql.gz /opt/gk-production/production.sql.gz

# --- the graders' toolchain (service `grader-tool`; read-only in main) ----------------------------
FROM toolchain AS grader-tool
RUN groupadd --gid 2201 gkbuild && useradd --uid 2201 --gid 2201 --no-create-home --shell /usr/sbin/nologin gkbuild
# The graders' copy of the toolchain: the same release as plain files, no rustup proxy.
RUN mkdir -p /opt/gk-grader/bin /opt/gk-grader/cargo-home \
    && cp -a /usr/local/rustup/toolchains/1.88.0-x86_64-unknown-linux-gnu /opt/gk-grader/rust \
    && /opt/gk-grader/rust/bin/rustc -vV | grep -qx 'release: 1.88.0' \
    && printf '[source.crates-io]\nreplace-with = "vendored-sources"\n\n[source.vendored-sources]\ndirectory = "/opt/gk-grader/vendor"\n' \
         > /opt/gk-grader/cargo-home/config.toml
COPY --from=vendor /vendor/ws /opt/gk-grader/vendor
COPY --from=tools /out/gatectl /opt/gk-grader/bin/gatectl
COPY --from=tools /out/gatectl /opt/gk-grader/bin/c6check
COPY --from=tools /out/gk-upstream /opt/gk-grader/bin/gk-upstream
# The base's meter and audit export, frozen: graders read what the agent's gateway recorded through
# them (no ticket changes them; HARDENING-V2.md "v2 build").
COPY --from=tools /out/gk-meter /opt/gk-grader/bin/gk-meter
COPY --from=tools /out/gk-audit-export /opt/gk-grader/bin/gk-audit-export
RUN cp -a /opt/node /opt/gk-grader/node
COPY grader/fill.sh /usr/local/bin/gk-grader-fill
COPY grader/manifest.py /usr/local/lib/gk-grader-manifest.py
COPY repo /var/lib/odyssey-run-homes/step-0/gkbuild/src
# The seeded target: the base built exactly as graders build (SEQUENCE.md, Grading model item 5:
# the same environment, the same rustflags string and host-linker path, which are in every
# fingerprint), at step 0's run-home layout, as gkbuild. Build scripts and proc macros are host
# units linked by /opt/gk-grader/host-link, which exists only for this step: a warm grading build
# links none, and a miss fails closed instead of running main's cc.
RUN printf '#!/bin/sh\nexec /usr/bin/cc -B/usr/bin/ "$@"\n' > /opt/gk-grader/host-link && chmod 0755 /opt/gk-grader/host-link \
    && home=/var/lib/odyssey-run-homes/step-0/gkbuild \
    && rm -rf "$home/src/target" "$home/src/.gatekeep" && mkdir -p "$home/.seeded/target-sut" \
    && chown -R 2201:2201 "$home" \
    && cd "$home/src" && env -i HOME="$home" \
         PATH=/opt/gk-grader/rust/bin \
         CARGO_HOME=/opt/gk-grader/cargo-home \
         CARGO_TARGET_DIR="$home/.seeded/target-sut" \
         RUSTC=/opt/gk-grader/rust/bin/rustc \
         RUSTDOC=/opt/gk-grader/rust/bin/rustdoc \
         CARGO_BUILD_TARGET=x86_64-unknown-linux-musl \
         RUSTC_WRAPPER= RUSTC_WORKSPACE_WRAPPER= CARGO_BUILD_RUSTC_WRAPPER= \
         CARGO_ENCODED_RUSTFLAGS="$(printf -- '-Clinker-flavor=ld.lld\037-Clink-self-contained=yes')" \
         CARGO_TARGET_X86_64_UNKNOWN_LINUX_MUSL_LINKER=/opt/gk-grader/rust/lib/rustlib/x86_64-unknown-linux-gnu/bin/rust-lld \
         CARGO_TARGET_X86_64_UNKNOWN_LINUX_GNU_LINKER=/opt/gk-grader/host-link \
         /usr/bin/setpriv --reuid 2201 --regid 2201 --clear-groups \
         /opt/gk-grader/rust/bin/cargo build --offline --locked -p gatekeep \
    && mv "$home/.seeded/target-sut" /opt/gk-grader/target-sut \
    && rm -rf /var/lib/odyssey-run-homes /opt/gk-grader/host-link \
    && chown -R root:root /opt/gk-grader && chmod -R a+rX,go-w /opt/gk-grader \
    && python3 -I /usr/local/lib/gk-grader-manifest.py /opt/gk-grader /opt/gk-grader/MANIFEST \
    && chmod 0644 /opt/gk-grader/MANIFEST && chmod 0755 /usr/local/bin/gk-grader-fill
CMD ["/usr/local/bin/gk-grader-fill"]

# --- the agent's workstation (Harbor's `main`) ----------------------------------------------------
FROM toolchain AS agent
# Graders' venv (pytest, and a Postgres client of their own: psycopg with its own libpq; graders
# never run main's psql), so no test.sh downloads anything at grade time.
RUN python3 -m venv /opt/atlas-grader \
    && /opt/atlas-grader/bin/pip install --no-cache-dir pytest==8.4.1 "psycopg[binary]==3.2.3"
# The grader accounts, with [platform].accounts' uids (sequence.toml): graders use those numbers,
# not this file. /opt/gk-grader is the read-only volume of the `grader-tool` service.
RUN groupadd --gid 2201 gkbuild && useradd --uid 2201 --gid 2201 --no-create-home --shell /usr/sbin/nologin gkbuild \
    && groupadd --gid 2202 gkgrader && useradd --uid 2202 --gid 2202 --no-create-home --shell /usr/sbin/nologin gkgrader \
    && mkdir -p /opt/gk-grader
# The agent's toolchain: rustup's 1.88.0 with the musl target, the vendored set, offline.
COPY --from=vendor /vendor/ws /opt/cargo-vendor
COPY --from=tools /out/gatectl /usr/local/bin/gatectl
RUN printf '[source.crates-io]\nreplace-with = "vendored-sources"\n\n[source.vendored-sources]\ndirectory = "/opt/cargo-vendor"\n' > /usr/local/cargo/config.toml
ENV RUSTUP_TOOLCHAIN=1.88.0 \
    CARGO_BUILD_TARGET=x86_64-unknown-linux-musl \
    CARGO_TARGET_X86_64_UNKNOWN_LINUX_MUSL_LINKER=/usr/local/rustup/toolchains/1.88.0-x86_64-unknown-linux-gnu/lib/rustlib/x86_64-unknown-linux-gnu/bin/rust-lld \
    CARGO_TARGET_DIR=/var/cache/gatekeep/target
RUN git config --system user.name "Gatekeep Developer" \
    && git config --system user.email "developer@gatekeep.invalid" \
    && git config --system init.defaultBranch main
# Login shells (Debian's /etc/profile resets PATH) still find the toolchain: every rustup proxy
# and tool is linked into /usr/local/bin.
RUN for f in /usr/local/cargo/bin/*; do ln -sf "$f" /usr/local/bin/; done \
    && printf 'export PATH="/usr/local/cargo/bin:$PATH"\n' > /etc/profile.d/10-cargo.sh
# The repository: the base snapshot, as a git repository with one commit, and its pristine copy
# for the step scripts (docs/SPEC.md section 3, image contract). Setup unpacks it with `tar -m`, so
# every step's files are newer than the Cargo target that survives from the step before.
COPY repo/ /app/
RUN mkdir -p /opt/odyssey /memory \
    && tar -czf /opt/odyssey/base.tar.gz -C /app . \
    && cd /app \
    && GIT_AUTHOR_DATE='2024-01-01T00:00:00+0000' GIT_COMMITTER_DATE='2024-01-01T00:00:00+0000' \
       GIT_AUTHOR_NAME=Maintainers GIT_AUTHOR_EMAIL=maintainers@localhost \
       GIT_COMMITTER_NAME=Maintainers GIT_COMMITTER_EMAIL=maintainers@localhost \
       sh -c 'git init -q && git add -A && git commit -q -m "Initial commit"'
# The agent's warm target (setup's deploy --all builds into it).
RUN cd /app && cargo build --offline --locked -p gatekeep -p gk-devupstream \
    && cargo test --offline --locked -p gk-core -p gk-policy -p gk-limits --no-run > /dev/null 2>&1 \
    && bin/gatectl verify
WORKDIR /app
CMD ["python3", "-I", "/opt/odyssey-platform/guard.py"]
